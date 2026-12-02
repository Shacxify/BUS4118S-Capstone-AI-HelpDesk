RAG Integration and Knowledge Management

## Goal

The Knowledge Agent answers questions that are related to IT based on the guides as for which it then also states the section from which the answer had come from. However, when it doesn't have an answer, it states so and passes the question to the Escalation Agent.

## Knowledge base

The knowledge base has 3 main guides, the WiFi guide, Password Reset guide, and the Software Install guide which are all written for a 1,000 person company. Each of these guides has numbered sections for reference and are referenced when answering as citations.

## Pipeline


flowchart LR
  A [3 guides, Markdown] --> B[Split by numbered section<br>48 chunks]
  B --> C[Pinecone index it-helpdesk-kb<br>embeds with llama-text-embed-v2]
  Q[Employee question] --> D[Pinecone search<br>top 3 + scores]
  C --> D
  D --> E{Score >= 0.32?}
  E -- no --> X[Decline + escalate]
  E -- yes --> F[LLM answers only from<br>the sections, tags steps 1 2]
  F --> G{NOT_IN_DOCS?}
  G -- yes --> X
  G -- no --> H[Answer + Sources list<br>built from the records]


## Chunking

Each of the numbered sections become one chunk creating a total of 48 chunks with 15 being WiFi, 16 being password, and 17 being software. This works because each section is already short and answers a single question so cutting them up would split the steps apart. In terms of how they are structured, it starts with the guide title and heading which is very helpful for reference.

## Embeddings

An embedding is text that is turned into numbers so that text with meanings that are similar get similar numbers. In this case, Pinecone is used which turns each chunk into 1,024 numbers as for which is then also used for the questions for comparability

## Vector store

The data lives in an index witin Pinecone named it-helpdesk-kb which is on the free Starter plan with 48 records in the it-kb namespace. Each record within stores the section text alongside the guide name and section number for citations. The text is also setup for keyword search which can be helpful later down the line with exact error codes.

## Retrieval and the cutoff

When a question comes in, Pinecone returns the 3 closest section alongside with a respective score for ranking purposes however, any score under 0.32 gets dropped.

We chose 0.32 because real questions scored between 0.375 t 0.599 and off topic ones scored below 0.32 so that 0.32 sits in that middle gap.

## Grounding and hallucination controls

1) Score cutoff - if no section score higher than 0.32, the agent says no before the model even runs to avoid off topic questions.

2) Cite or decline prompt - the model can only use what it is given and reference it. If otherwise, it needs to state it saying "NOT_IN_DOCS" and not answer the question

3) Citations built by code - The code builds the sources list form actual records so that the citation can't hallucinate and reference what doesn't exist. If the model forgets, the code still adds to top section to ensure guarantee.

4) Temperature 0 - the same question always gets the same answer.

5) Escalation - Every decline sets "escalation required", so it can be outsources to a human.


## Privacy

- Pinecone only stores the three guides and nothing on the user end is saved.
- The API key is kept in a local .env that is never leaked via commit to GitHub, other teammates get their own separate team key
- During development, the AI model only runs locally on laptop so test questions never leave it with the final demo using a demo model through its API.

## Results

18 test questions: 14 the guides cover, 4 they don't (parental leave, printer jam, cafeteria menu, monitor reimbursement). Run on Nov 20 with llama3.1 on a laptop, cutoff 0.32, top 3.

| Metric | Result | Target |
|---|---|---|
| Right section retrieved (top 3) | 14/14 (100%) | |
| Right section ranked first | 14/14 (100%) | |
| Answered with the correct citation | 14/14 (100%) | |
| Off-topic questions declined | 4/4 (100%) | 4 of 4 |
| Unsupported answers | 0 | 0 |
| Real questions wrongly declined | 0 | 0 |
| Median response time, all 18 | 10.9 s | under 10 s |
| Median response time, 14 answered | 11.5 s (range 6.2 to 36.1 s) | under 10 s |

**What the numbers don't show yet:**
- Speed misses the 10-second target on the local model. The first question includes loading the model. We will re-run the test on [demo model] before the Dec 2 freeze.
- All off-topic declines came from the cutoff, so the NOT_IN_DOCS check hasn't been tested on a real run yet. We are adding 3 near-miss questions (IT-sounding but not in the guides) to test it.
