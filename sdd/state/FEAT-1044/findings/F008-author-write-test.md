# F008 — Live write test on one optional activity (pre-production copy, 2026-12-18, approved by the app owner)
## Summary
1. `fsm.activity.action_done([id])` over XML-RPC APPLIED the write (state done, completed_by = integration user) but the
   call raised an XML-RPC Fault: server-side `TypeError: cannot marshal None unless allow_none is enabled` — action_done
   returns None and Odoo's xmlrpc/2 endpoint marshals the result after the transaction committed.
   So a Fault is NOT proof of rollback for a method that returns None; `_server_answered` (fieldservice.py:106) assumes
   it is.
2. `write([id], {"completed_by": <rep user>})` → True; read-back shows the representative's user; completed_on kept;
   write_uid stays the integration user. "readonly" field definitions are writable over RPC here.
3. Reverting with `write({"state": "todo", "completed": False, "completed_by": False, "completed_on": False})` → True.
   The order stayed in its draft stage; the final state equals the initial one.
## Citations
- packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py:106-117
## Notes
Identifiable evidence is kept by the consuming application.
