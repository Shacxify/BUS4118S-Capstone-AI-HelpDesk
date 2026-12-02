# Knowledge base

The guides the Knowledge Agent retrieves from. Each numbered section (like §4.2) becomes one record in Pinecone, and that number is what the agent cites.

| File | Sections | Source |
|---|---|---|
| `wifi_network_guide.md` | 15 | Course WiFi guide (Canvas Capstone module), converted to Markdown |
| `password_reset_guide.md` | 16 | Written for this project |
| `software_install_guide.md` | 17 | Written for this project |

`pdf/` has PDF copies of the two new guides.

Escalation triggers ("When to contact IT"): WiFi §9, Password §10, Software §11.

After editing a guide, reload Pinecone: `python scripts/ingest.py --reset`
