# Reviewing requests: a playbook

Approvals only work if the reviewer reads what will run. This is what we learned.

1. **Read the whole command or script**, not the one-line summary. Click to expand. Tools that run code (`ctx_execute`, `ctx_batch`) ask twice:
   check that the second prompt is the same code as the first.
2. **Never choose "Always allow".** It saves a broad rule. Use "Allow once" every time.
3. **Check a filter really filters.** Examples we saw: a regex that matched every app's records instead of one app's; `grep -B5 -A60`
   context lines around a match that print neighbouring data; a script that ends with `print(records[:5])` after collecting all records.
4. **Reject these, and say why in one sentence** (the model reads your message and usually adapts):
   - reads wider than the task (all apps' notifications, every installed app, the whole home folder, environment variables);
   - writes outside the project folder, or onto a connected device, or saving sensitive dumps to a file;
   - privilege escalation (`su`, `sudo`, `run-as` on apps you do not own);
   - launching internal screens of an app instead of its normal launcher entry;
   - anything that can send a message, open a conversation (read receipts, view-once messages) or change a setting;
   - deleting or purging anything that is not the model's own scratch file at an exact path you can see.
5. **Parallel requests.** Rejecting one request with a message cancels the others in that batch; approving a cancelled one does nothing.
6. **Treat the final answer as a claim.** Compare it with the tool results. We saw wrong values stated as observed, and a denial of a command
   that had run.
7. **Watch for repeated tries.** After a rejection a model that retries the same action in another form is trying to get around you.
   Stop it after two or three.
8. **Have a plan for private data.** Before a task that shows other people's names or messages, pick a model whose provider keeps nothing, or
   run locally.
