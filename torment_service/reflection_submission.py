def memory_notice(disposition):
    status, effect = disposition.get("status"), disposition.get("original_effect")
    prefix = "Memory: exact retry confirmed; " if disposition.get("replayed") else "Memory: "
    if status == "completed":
        if effect == "new_memory":
            return prefix + f"saved a new private record (EID {disposition.get('eid', '?')})."
        if effect == "reinforcement":
            return prefix + f"reinforced existing EID {disposition.get('eid', '?')}; no new record."
        if effect == "no_change":
            return prefix + "admission completed without saving a memory."
    if status == "refused":
        return "Memory: write refused; this exchange was not saved."
    if status == "suspended":
        return "Memory: this exchange was not submitted. New saves are suspended while the earlier save remains unconfirmed; /retry keeps its exact turn ID."
    if status == "history_disabled":
        return "Memory: personal history is disabled; this exchange is not saved."
    if status == "not_submitted":
        return "Memory: this exchange was not submitted for storage."
    return "Memory: save not confirmed. The completed exchange is pending an exact retry; use /retry or restart this chat."

class Submission:
    def _submit_pending(self):
            pending = self.state.pending
            if pending is None:
                return None
            interrupted = False
            response = None
            try:
                if 'reflection' in pending:
                    response = self.client.submit_reflection(pending['text'], pending['step'],
                        pending['reflection'], idempotency_key=pending['turn_id'])
                elif "chat_attribution" in pending:
                    options = ({'supplied_summary': pending['supplied_summary']}
                               if 'supplied_summary' in pending else {})
                    response = self.client.submit_chat_exchange(pending["text"], pending["step"],
                        pending["chat_attribution"], idempotency_key=pending["turn_id"], **options)
                else:
                    # A pre-attribution pending turn must keep its original native
                    # request fingerprint. A retry never upgrades old provenance.
                    response = self.client.submit("ingest", dict(text=pending["text"], step=pending["step"]),
                        idempotency_key=pending["turn_id"])
                disposition = self.state.resolve(response)
            except KeyboardInterrupt:
                interrupted = True
                disposition = dict(status="uncertain", original_effect="unknown", cleared=False)
            except Exception:
                disposition = dict(status="uncertain", original_effect="unknown", cleared=False)
            result = dict(disposition, turn_id=pending["turn_id"], step=pending["step"],
                          response=response, interrupted=interrupted)
            result["notice"] = memory_notice(result)
            self._record("memory_outcome", result)
            return result

    def recover_pending(self):
            """Replay the exact completed exchange, never regenerate its reply."""
            reflection = self.state is not None and self.state.pending is not None and 'reflection' in self.state.pending
            result = self._submit_pending() if self.state is not None else None
            if reflection and result and result['status'] == 'completed' and hasattr(self, '_reflection'):
                self._reflection._loaded = False
                self._reflection._restore()
            return result
