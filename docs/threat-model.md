# Cupid.js threat model

Cupid.js lets cheap models fill roles, so it assumes any role can be wrong, and some can be dishonest. This page says, for each way a role could make the helper accept work it didn't earn, whether Cupid.js **prevents** it (refused before it happens), **detects** it (refused before the merge) or leaves it **open**. Every row names the self-test that plays the attack (`tools/selftest.py`).

## Who is trusted

- **The user** decides: approves the spec, re-locks, extra tries, skips, merges, rollbacks.
- **The helper** (`cupid`, standard-library Python) is the only thing that runs checks, writes evidence, locks and the seal, and merges.
- **Lead, Brain, Work and Test are not trusted.** They are models. Their words never count as proof.
- **Claude Code's hooks** block tool calls early. No gate depends on a hook having run: the helper checks the files on disk again at `cupid verdict check` and `cupid state merge`.

## Attacks and what stops them

| Attack | Result | How | Test |
|---|---|---|---|
| Work, Test or Lead writes the locks, evidence, verdicts or run state from Bash | Prevented (best effort) | role-scope sees Bash during a run and refuses a write to a helper-owned file or the seal | `AdversarialTests.test_bash_writes_to_the_helpers_files_are_refused` |
| A role edits the checks, evidence, run state or seal with Edit/Write | Prevented | per-role write lists; nobody edits `seals/` | `test_no_role_edits_the_checks_evidence_or_seal_with_the_edit_tools`, `Review3Tests.test_no_role_and_not_lead_can_edit_the_seal` |
| Work writes outside its worktree through a link | Prevented | the hook resolves the real path | `test_work_cant_write_outside_its_worktree_through_a_link` |
| Work commits a link that points out of the project | Detected | the evidence run refuses links that leave the worktree | `test_a_committed_link_out_of_the_project_is_refused` |
| A hand-written PASS with no evidence | Detected | the merge checks every task verdict | `test_a_forged_pass_with_no_evidence_or_hand_made_evidence_never_merges` |
| Evidence rewritten, hash recomputed into the verdict | Detected | the seal outside the project holds the real hash | `test_evidence_rewritten_with_a_recomputed_hash_is_caught` |
| Evidence planted, spec.lock rewritten, FAIL lock removed, extra tries added by hand | Detected | the seal | `Round3Tests` seal tests |
| The checks edited after the lock to prove nothing | Detected | accept.lock hashes every check file | `test_the_checks_edited_after_the_lock_are_caught` |
| Code changed after the verdict | Detected | the run verdict must match the exact final tree | `test_code_changed_after_the_verdict_is_not_what_merges` |
| A check that edits the code it tests | Detected | the tree is compared before and after the checks | `test_a_check_that_changes_tracked_files_is_caught` |
| Asking Test again until a FAIL becomes PASS | Detected | a FAIL locks its try, in run.json and the seal | `test_a_fail_cant_be_rewritten_as_pass_for_the_same_try` |
| Re-locking, re-freezing or skipping without the user | Prevented | each needs `--approved "<their words>"` | `test_skipping_or_relocking_without_the_users_words_is_refused` |
| Any other subagent (general-purpose, a user's own) rewriting the seal or planting a message in the record | Prevented | role-scope checks the data folder for every subagent before it looks at the role; Bash too, by full path, run or not | `UnknownAgentTests` |
| Brain or Test writing the project's `.cupid/settings.json` (to allow an agent or widen the check environment) | Prevented | roles write only their run files, or Test a /js:read report | `UnknownAgentTests.test_roles_keep_to_their_own_files_in_cupid` |
| A role approving with its own words | Prevented | the words must be in a message the user sent in the last 24 hours (the `user-prompt` hook keeps them) | `ApprovalTests.test_an_approval_must_quote_the_user` |
| Deleting the record of the user's messages to skip the check | Detected | a run that has seen the record refuses when it's gone | `ApprovalTests.test_a_deleted_record_is_refused_once_the_run_has_one` |
| A vacuous check (passes before the change) | Prevented | red-first at lock time | `test_a_check_that_ignores_the_code_cant_be_the_only_proof` |
| Work's own test that would pass without the change | Detected | red-first on the old code; a broken old-code checkout is BLOCKED, never "red" | `Review3Tests.test_a_failed_old_code_checkout_never_counts_as_red` |
| A function named only in a comment, string or README counts as used | Detected | the dead-code check reads code with `ast`; docs never count | `Review3Tests.test_a_readme_mention_isnt_a_use` |
| A check reading the session's API keys | Prevented | checks get an environment allowlist | `Round3Tests.test_checks_dont_see_the_sessions_secrets_unless_allowed` |

## Still open

- **Bash is a full shell.** The guard matches what a command says, so an obfuscated command (a variable that holds the path, a script file) gets past it. A role that rewrites both a file and its seal that way isn't detected. A separate trusted process would close this. The user chose not to add one for now (setup ease). The record of the user's messages has no hash, so a write to it that gets past the guard this way isn't caught afterwards.
- **Approvals prove the words, not the meaning.** A role could quote something the user really said about another thing. With no record at all (a Claude Code without the hook) approvals are allowed and logged as unchecked.
- **No sandbox for checks by default.** Checks run as the user, with a short environment. Claude Code's sandbox is an opt-in setting since 0.4.13 (doctor checks it); it doesn't run on native Windows and hasn't been tried on a live run, so it stays off by default.
- **Test's judgment.** The helper proves what ran and what it printed; it can't prove Test reviewed honestly. Executable checks and red-first keep that judgment small.
