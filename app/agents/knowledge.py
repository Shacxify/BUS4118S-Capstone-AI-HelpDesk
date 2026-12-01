"""Knowledge Agent: answers from the knowledge base using RAG.

Flow: load docs from kb/ -> split into chunks -> embed -> store in a vector DB
-> retrieve the top matches -> answer grounded only in those matches.

TODO (owner):
- Build the vector store from kb/ (Chroma locally, Pinecone if we go hosted).
- Ground the answer in retrieved chunks only, to keep hallucinations down.
- Set resolved=False when retrieval comes back empty or the guide says
  "contact IT" (section 9 of the WiFi guide lists the escalation triggers).
"""
from app.state import HelpDeskState


def knowledge_agent(state: HelpDeskState) -> HelpDeskState:
    # Placeholder until RAG is wired in.
    return {
        "answer": "Knowledge Agent placeholder: RAG over kb/ goes here.",
        "resolved": True,
    }
