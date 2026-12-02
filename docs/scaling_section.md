Scaling

Our current prototype has 3 guides and 48 sections as a real company of about 1,000 people would have hundreds of documents across multiple divisions and this section covers what changes as it grows.

## 1. More content, same pipeline

When there is new content, the new documents get loaded on a schedule form where they already exist. Each section already has a fixed ID so that re-loading just updates it instead of adding a copy. Only the changed files get re-embedded.

## 2. Namespaces and filters

Each department gets their own namespace and the intake agent's category picks which namespace to search which keeps searches small and controls who can see what. Alongside this, filters such as guide, operating system, or office narrow the results down even more.

## 3. Better retrieval for a bigger knowledge base

- Keyword plus meaning search : exact strings like error 1603 match better through keyword search, this means that you'd run both searches and combine the results.
- Reranking : pull the top 10 sections and enable a reranking model to sort them so that the best 3 are sent to the AI
- Re-tune the cutoff : 0.32 came from the 18 test questions, so re-test and adjust it as the documents continue to grow.

## 4. Load and speed

As the traffic grows, pinecone handles more searches on its own. The Knowledge Agent doesn't store anything in between requests so that you can run more copies of it. However, most of the wait comes from the AI model, not the search so a hosted model and caching common answers can help out with the speed issue the most.

## 5. Cost

| Plan | Price | Fits |
|---|---|---|
| Starter | Free (2 GB storage, about 2M writes and 1M reads a month) | Our prototype: 48 records uses a tiny fraction |
| Builder | $20/month flat | A pilot with one department |
| Standard | $50/month minimum, then pay for usage | A company-wide rollout |
| Enterprise | $500/month minimum | Large companies needing extra security and support |

Starter and Builder stop at their limits instead of billing extra, so a pilot can't run up a surprise bill.

## 6. Keeping quality from slipping

- Re-run test questions every time the documents change before the new version goes live
- Log every decline as they show IT which topics are missing from the guides
- Add thumbs up or down to the answers and review the thumbs down ones every week.

## 7. Access control

Keep sensitive documents (security runbooks, HR policies) in separate namespaces or indexes with role-based access, and keep an audit log of who searched what.
