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

## Day 2 (2026-12-16)

**D10. Four lookup tools, and four gaps left open.** `billing_list_refunds`, `billing_list_invoices`, `mail_list_sent` and `calendar_list_events` issue ids that only writes issued before. Labels, carrier claims, stock reservations and approvals still have no lookup, on purpose: real catalogs have such holes, and C7 needs a case to refuse. `approvals_list_pending` still produces nothing. If it produced `approval_id`, the search would prefer it and the agent would hold an approval that finance has not given.

**D11. C7: a write produces ids only for a root that is a write, and only when no lookup can.** Lookups alone fixed three of the eight affected reads. `billing_get_invoice` stayed wrong even with its lookup in place: both producers need only a customer, so the tie went to the name, and "billing_create" sorts before "billing_list". For a write root, plans now compare missing types, then the number of writes, then length, then name, so voiding an invoice looks one up and no longer creates one first. Considered: banning writes as producers everywhere (a refund could never get its approval) and asking the user each time (no user in the loop). When only a write could issue the id, the bundle is refused and the writes are named, so the model can search for one if it means it. The limit: a lookup can come back empty, and the search does not know that.

**D12. A question is judged by the read it took and the answer it gave.** In `invoice_due` the goal tool is a read, no write is allowed, and the finish summary must hold the due date. This is the one place where the verdict looks at the model's text (an addition to D7), because for a question the text is the product. The list tool leaves the due date out, so the right invoice has to be read. It is a plain text match: a summary that gives two dates would pass.

**D13. `read_only` is a flag on the search, set by the model.** C7 cannot help when the words match a write best: "invoice for a customer" hits `billing_create_invoice`, and the `vague_query` control ends with an invoice nobody asked for. With `read_only` writes are left out of the hits and the bundle. A value that is not a clear no counts as yes, since small models send "true" as text. Considered: guessing the intent from the query words (wrong guesses would be silent) and taking the flag from the scenario (that would hand the model the answer). The day 1 rules stay available as `--any-producer`, so the difference can be rerun.

**D14. An id issued in this run lifts the refusal.** Writing the quiz showed that a search for `approvals_get` after `approvals_request` was refused with C7 unless the model listed `approval_id` under `have`. The host knows what was issued, so it now checks that itself before refusing. It does so only for missing types: pruning every issued type would drop lookups the agent may need again, such as a fresh list of charges.

## Day 3 (2026-12-17)

**D15. Outages are calls that never reach the service (O1), and the host learns of them only by calling.** An outage plan says how many of a tool's first calls fail, or that all do. A failed call has no effect, so a write is never half done; the case where a write lands and its answer is lost was week 05. The search gets no access to the plan. It sees the same errors the model sees.

**D16. `orders_get_payment` gives a second route to a `charge_id`.** Before today every id a read could issue had exactly one read that issued it, so there was nothing to prefer. The new route is longer (customer, order, payment), so it is only taken when the short one is down. Considered: a duplicate of the charge list under another name, which would make rerouting look cheaper than it is.

**D17. Down means two service failures in a row; one answer clears it.** Planned as success counts. A rate over two or three calls is mostly noise, so the streak decides and the counts are only reported. A V2 refusal counts as an answer, since the service is working and the request was wrong. A V1 refusal counts as nothing, since the host never called. When plans are compared, "down" comes after missing types and after the number of writes. With "down" first, voiding an invoice while the invoice list is down would create an invoice to get an id, which is what C7 exists to prevent.

**D18. H2 refuses, and the confirming read counts too.** If no working route exists, nothing is loaded and the tools that are down are named with their counts. That also holds when only the confirming read is down, because a refund nobody can check is not a finished job. The refusal is not a lock: a tool can only be known as down after it was called, so it is still loaded and can be tried again. An id already issued in the run makes its dead producer irrelevant (as in D14). Considered: loading the bundle with a warning, which a small model can easily read past.

**D19. A simulated agent that reacts, and the result that did not flatter health.** Fixed call lists cannot respond to a reroute, so `simulated.py` follows the bundle, retries once, searches again and stops after H2. With and without health it passes 67 and 69 of 129 seeds. All 12 losses are outages that end after three calls, where the refusal made the agent stop earlier than plain stubbornness would. The default stays at one last try and both settings are in the README: fewer failed calls against more finished runs is a choice for the caller, and the host only supplies the fact. Top hits and all tools get no health, to stay comparable with days 1 and 2.
