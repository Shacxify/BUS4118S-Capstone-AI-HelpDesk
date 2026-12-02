"""Offline tests: no Pinecone key, no Ollama, no internet needed.

    python tests/knowledge_offline_checks.py

Checks the chunker, the agent's guard rails (cutoff, NOT_IN_DOCS, citations),
the LangGraph node, and the real Pinecone SDK calls against a fake local server.
"""

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.knowledge import config, store  # noqa: E402
from app.knowledge.agent import NOT_FOUND, answer  # noqa: E402
from app.knowledge.chunking import load_kb  # noqa: E402
from app.knowledge.node import knowledge_node  # noqa: E402
from app.knowledge.store import Hit  # noqa: E402

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    if not cond:
        raise AssertionError(label)
    passed += 1
    print(f"  ok  {label}")


class FakeLLM:
    def __init__(self, reply: str):
        self.reply, self.calls = reply, 0

    def invoke(self, prompt: str):
        self.calls += 1
        self.last_prompt = prompt

        class Msg:
            content = self.reply

        return Msg()


def hit(id_, score, section="4.2", title="Connected to WiFi but No Internet Access"):
    return Hit(id=id_, score=score, doc_id=id_.rsplit("-", 1)[0], doc_title="WiFi & Network Troubleshooting",
               section=section, section_title=title, text=f"text of {id_}")


def check_chunker():
    print("Chunker")
    chunks = load_kb(config.KB_DIR)
    ids = {c.id for c in chunks}
    by_doc = {}
    for c in chunks:
        by_doc[c.doc_id] = by_doc.get(c.doc_id, 0) + 1
    check(set(by_doc) == {"wifi_network_guide", "password_reset_guide", "software_install_guide"}, "3 docs found")
    check("wifi_network_guide-4.2" in ids, "WiFi 4.2 is its own chunk")
    check("wifi_network_guide-4" not in ids, "empty parent heading 4 is skipped")
    check(by_doc["wifi_network_guide"] == 15, "WiFi guide has 15 sections")
    c42 = next(c for c in chunks if c.id == "wifi_network_guide-4.2")
    check(c42.text.startswith("WiFi & Network Troubleshooting\nTroubleshooting Specific Issues > Section 4.2"),
          "subsection text carries doc + parent title")
    check(c42.citation == "WiFi & Network Troubleshooting §4.2 (Connected to WiFi but No Internet Access)", "citation format")
    check(all(c.body for c in chunks), "no empty chunks")
    check(all(re.fullmatch(r"[A-Za-z0-9_.\-]+", c.id) for c in chunks), "IDs are plain ASCII")
    rec = c42.to_record()
    check(rec["_id"] == c42.id and rec["chunk_text"] == c42.text, "record has _id and chunk_text")
    return len(chunks)


def check_agent():
    print("Agent guard rails")
    llm = FakeLLM("should not be called")
    r = answer("cafeteria menu?", search_fn=lambda q: [hit("wifi_network_guide-12", 0.21, "12", "Conclusion")], llm=llm, min_score=0.4)
    check(r.escalate and llm.calls == 0, "low score declines without calling the model")

    llm = FakeLLM(NOT_FOUND)
    r = answer("printer jammed", search_fn=lambda q: [hit("wifi_network_guide-7", 0.55, "7", "Wired")], llm=llm, min_score=0.4)
    check(r.escalate and "don't answer" in r.reason, "NOT_IN_DOCS reply declines and escalates")

    hits = [hit("wifi_network_guide-4.2", 0.71), hit("wifi_network_guide-6", 0.52, "6", "VPN Troubleshooting")]
    llm = FakeLLM("Restart your computer [1]. Disconnect from VPN and test again [2].")
    r = answer("connected but no internet", search_fn=lambda q: hits, llm=llm, min_score=0.4)
    check(not r.escalate and r.used_sections == ["wifi_network_guide-4.2", "wifi_network_guide-6"], "[1] and [2] map to sections")
    check("Sources:" in r.answer and "§4.2" in r.answer, "answer ends with a Sources list")
    check("[1] text of wifi_network_guide-4.2" in llm.last_prompt, "prompt contains the numbered sections")

    llm = FakeLLM("Restart your computer.")
    r = answer("connected but no internet", search_fn=lambda q: hits, llm=llm, min_score=0.4)
    check(r.auto_cited and r.used_sections == ["wifi_network_guide-4.2"], "missing [n] gets the top section and is flagged")

    llm = FakeLLM("Try this [7].")
    r = answer("connected but no internet", search_fn=lambda q: hits, llm=llm, min_score=0.4)
    check(r.used_sections == ["wifi_network_guide-4.2"], "out-of-range [7] is ignored")

    check(answer("   ", search_fn=lambda q: hits, llm=llm).escalate, "empty question escalates")


def check_node(monkey_answer):
    print("LangGraph node")
    import app.knowledge.node as node_mod

    original = node_mod.answer
    node_mod.answer = monkey_answer
    try:
        out = knowledge_node({"messages": [{"role": "user", "content": "wifi no internet"}]})
        check(out["rag_query"] == "wifi no internet", "reads the last user message (dict messages)")
        check(set(out) >= {"retrieved_docs", "knowledge_answer", "escalation_required", "final_answer"}, "returns the expected keys")
        try:
            from langchain_core.messages import AIMessage, HumanMessage

            out = knowledge_node({"messages": [HumanMessage(content="vpn drops"), AIMessage(content="hi")]})
            check(out["rag_query"] == "vpn drops", "reads LangChain HumanMessage objects")
        except ImportError:
            print("  --  langchain_core not installed, skipped message-object test")
    finally:
        node_mod.answer = original


class FakePinecone(BaseHTTPRequestHandler):
    docs: dict = {}
    requests: list = []

    def log_message(self, *args):  # keep test output quiet
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        FakePinecone.requests.append((self.path, body))
        ns = self.path.split("/")[2]
        if self.path.endswith("/documents/upsert"):
            for d in body["documents"]:
                FakePinecone.docs[d["_id"]] = d
            reply = {"upserted_count": len(body["documents"])}
        elif self.path.endswith("/documents/search"):
            clause = body["score_by"][0]
            q = set(re.findall(r"[a-z0-9]+", clause["query"].lower()))
            scored = []
            for d in FakePinecone.docs.values():
                words = set(re.findall(r"[a-z0-9]+", d["chunk_text"].lower()))
                overlap = len(q & words) / (len(q) ** 0.5 * len(words) ** 0.5 or 1)
                scored.append((overlap, d))
            scored.sort(key=lambda x: -x[0])
            fields = body.get("include_fields") or []
            matches = [{"_id": d["_id"], "_score": round(s, 4), **{k: d[k] for k in fields if k in d}}
                       for s, d in scored[: body["top_k"]]]
            reply = {"matches": matches, "namespace": ns, "usage": {"read_units": 1}}
        else:
            reply = {}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def check_sdk_against_fake_server(n_chunks: int):
    print("Real Pinecone SDK against a fake local server")
    server = HTTPServer(("127.0.0.1", 0), FakePinecone)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config.PINECONE_API_KEY = "test-key"
    config.INDEX_HOST = f"http://127.0.0.1:{server.server_address[1]}"
    store._client = store._index = None
    try:
        chunks = load_kb(config.KB_DIR)
        count = store.upsert([c.to_record(config.TEXT_FIELD) for c in chunks])
        check(count == n_chunks, f"upsert sent all {n_chunks} sections in batches")
        path, body = FakePinecone.requests[0]
        check(path == f"/namespaces/{config.NAMESPACE}/documents/upsert", "upsert hits the documents endpoint")
        check(set(body["documents"][0]) >= {"_id", "chunk_text", "doc_title", "section"}, "records carry our fields")
        hits = store.search("flush DNS cache Mac mDNSResponder", top_k=3)
        path, body = FakePinecone.requests[-1]
        clause = body["score_by"][0]
        check(clause["type"] == "embed" and (clause.get("field") == "chunk_text" or clause.get("fields") == ["chunk_text"]),
              "search asks Pinecone to embed the query")
        check(hits and hits[0].id == "wifi_network_guide-8" and hits[0].section == "8", "search results parse into Hits")
        r = answer("How do I flush DNS on a Mac?", llm=FakeLLM("Run sudo killall -HUP mDNSResponder [1]."), min_score=0.01)
        check(not r.escalate and r.used_sections[0] == "wifi_network_guide-8", "full path: Pinecone SDK -> agent -> citation")
    finally:
        server.shutdown()
        store._client = store._index = None


if __name__ == "__main__":
    n = check_chunker()
    check_agent()

    def fake_answer(q):
        from app.knowledge.agent import KnowledgeResult

        return KnowledgeResult(question=q, answer="ok [1]", citations=["x"], hits=[hit("wifi_network_guide-4.2", 0.7)])

    check_node(fake_answer)
    check_sdk_against_fake_server(n)
    print(f"\nAll {passed} checks passed.")
