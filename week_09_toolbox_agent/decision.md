# Decisions: Toolbox Agent

Append only. Each entry has the decision, the reason and what else was considered.

## Day 1 (2026-12-15)

**D1. Topic: tool search that returns sets a task can be finished with.** Loading tools on demand is now offered by the large model vendors, and a paper from 2026-12-02 (arXiv 2612.01375) shows the weak spot: hits without their prerequisites. It fits a small local model, where every schema in the prompt is expensive. Considered: repairing failed runs by partial replay (arXiv 2612.17271; week 06 already built replay) and typed plans with light judges (arXiv 2612.17231; close to the ledger of week 06).

**D2. Standard library only, `llm.py` copied from week 08.** Each week stays runnable on its own. A shared package would tie finished projects to later changes.

**D3. Dependencies are derived from types.** A parameter typed `charge_id` can only be filled by a tool that produces `charge_id`. Writing "needs approval first" by hand in each tool would drift from the parameters. Plain types (text, email, amount, date, number) can come from the task and have no producer. The limit: a precondition that does not pass an id along is invisible to the search.

**D4. BM25 over names and descriptions, not embeddings.** It needs no model and gives the same ranking each time, so a failing run points at the closure and not at the ranker. The price is wording: "charged" does not match "charge".

**D5. Closure rules.** C1 adds producers for every needed id type, recursively; among producers the one with the fewest missing types wins, then the shortest chain, then the name. C2 adds the read that confirms the hit when the hit is a write. Only the hit gets C2: confirming every write on the way would add `approvals_get`, and the approval's own result already proves it. C3 refuses a bundle that would pass the cap of loaded tools, whole: a cut bundle is the failure this project is about. C4 refuses a bundle with a type nothing produces and names the type. C5 ignores a claim to hold an id type unless a tool issued one in this run.

**D6. C6: only the best hit is loaded.** The first version fell through to lower hits when the best one was refused, and the `tight_cap` control ended up with the monthly refund report loaded, which helps nobody. Lower hits are now named under `also_found` and can be searched for.

**D7. Ids must be issued, and the verdict reads the world.** A real id such as `cus_204` is refused (V1) until a tool returned it, so a guess cannot pass by luck. V2 covers service rules: the approval must match the charge and sum, and a charge is refunded once. A run passes only with exactly one correct goal write, a confirming read of that same refund after it, no stray write, and `finish`.

**D8. Cost is schema tokens summed over turns, at four characters per token.** Schemas are sent on every turn, so loading early costs more than loading late. The estimate leaves out the search results themselves, which are longer for closure because each tool carries its reason. Day 6 should count both.

**D9. Controls declare outcome and exact rule list.** The `topk_same_calls` control replays the reference's calls, so only the search differs. It is a lower bound for top hits: `topk_searcher` shows an agent that searches again for each gap does pass, with 4 searches.
