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
| A role approving with its own words | Prevented | the words must be in a message the user sent (the `user-prompt` hook keeps them) | `ApprovalTests.test_an_approval_must_quote_the_user` |
| Quoting a yes out of a no ("ship it" from "do not ship it", "ok" from "look") | Prevented | the quote is whole words, and the whole message must read as a yes: a yes word, no no-word ("not", "but", "jangan"...), no question | `ApprovalLifecycleTests.test_a_no_never_approves`, `test_a_quote_is_whole_words` |
| Approving with a deferral ("ok later", "do it later", "ok nanti", "iya besok aja") | Prevented | later/tomorrow/nanti/besok-style words make a message not a yes; "Save for later" and "simpan untuk nanti" count only for the spec freeze, where both answers to /js:think's last question freeze | `ApprovalLifecycleTests.test_a_later_never_approves`, `test_save_for_later_answers_the_spec_question` |
| Using one yes twice, or a yes given to something else | Prevented | the helper records each question (action, target, run) when the command first runs without a yes; only a message after that answers it, once, for that action | `ApprovalLifecycleTests.test_one_yes_counts_once`, `test_a_yes_is_bound_to_its_question`, `test_words_from_before_the_question_dont_count` |
| Deleting the record of the user's messages to skip the check | Detected | a run that has seen the record refuses when it's gone | `ApprovalTests.test_a_deleted_record_is_refused_once_the_run_has_one` |
| Adding or dropping a line in the record of the user's messages | Detected | each line is chained to the one before by a hash, and the newest hash is in the run's seal; until the user writes again, no approval counts | `ApprovalLifecycleTests.test_an_edited_record_is_refused_until_the_user_speaks_again`, `test_a_dropped_last_message_shows_in_the_seal` |
| Writing the seal or the record from Bash through `cd <folder>` or a variable that holds the folder | Prevented | naming the folder and redirecting anywhere is refused | `BashBypassTests.test_caught` |
| Pointing the helper at a fake data folder (`CUPID_DATA_DIR=/tmp/fake cupid ...`, CLAUDE_PLUGIN_DATA, HOME), so it reads a fake seal and no record of messages | Prevented, and detected | the Bash guard refuses those assignments; each run records the data folder's `data-id` and the helper refuses a run seen through another folder | `Review4Tests.test_1_*` |
| A second command on a new line after a plain helper call; a program named `cupid` that isn't the helper | Prevented | the helper shortcut is one line only; any other `cupid` must resolve to the installed launcher | `Review4Tests.test_2_*`, `test_3_*` |
| Editing Cupid's global settings between runs (moving the home moves the seal), or its config or skills registry | Prevented | those files are the helper's at all times, for Lead, every subagent and Bash | `Review4Tests.test_4_*` |
| `perl -pi`, `awk -i inplace`, a quoted path with spaces, `/c/...` or `%USERPROFILE%` spellings | Prevented (best effort) | in-place editors count as writes; paths are compared in every spelling, ignoring case | `Review4Tests.test_5_*`, `test_6_*` |
| Skipping a tool or skill without the user | Prevented | `cupid state skip` takes the same question-and-yes as other approvals | `Review4Tests.test_7_*` |
| Moving Cupid's home (and with it the seal and the record of messages) without the user | Prevented | `cupid state settings set home` takes the question-and-yes (0.4.20) | `HomeMoveTests` |
| Work's JavaScript test that would pass without the change | Detected | run on the old code and on Work's commit with the project's own runner (0.4.20); a missing package is a flag, not a red | `JsRedFirstTests` |
| Widening the touch list by editing touch.txt and its hash in run.json | Detected | the hash is also in the seal | `Review4Tests.test_8_*` |
| A `keep` check the spec didn't ask for, or one that passes without the project (`true \|\| false`) | Prevented | keep only for criteria the spec marks `(keep)`; a keep check must fail in an empty folder | `ChecksThatProveNothingTests.test_9_*` |
| A `change` check that only notices "something changed" (a new commit, a diff) | Prevented | it must still fail on the base plus a harmless comment, committed | `ChecksThatProveNothingTests.test_10_*` |
| A vacuous check (passes before the change) | Prevented | red-first at lock time | `test_a_check_that_ignores_the_code_cant_be_the_only_proof` |
| Work's own test that would pass without the change | Detected | red-first on the old code; a broken old-code checkout is BLOCKED, never "red" | `Review3Tests.test_a_failed_old_code_checkout_never_counts_as_red` |
| A function named only in a comment, string or README counts as used | Detected | the dead-code check reads code with `ast`; docs never count | `Review3Tests.test_a_readme_mention_isnt_a_use` |
| A check reading the session's API keys | Prevented | checks get an environment allowlist | `Round3Tests.test_checks_dont_see_the_sessions_secrets_unless_allowed` |

## Still open

- **Bash is a full shell.** The guard matches what a command says. A path the command computes (`$(...)`, an environment variable it reads, pieces joined in Python), a script file, or a command decoded from base64 gets past it; `BashBypassTests.test_known_gaps` plays each. A crude write that way (a line without its hash) still shows in the record's hash chain. The harmless-edit probe catches a check that notices any change, not one that notices only a change to a specific file the touch list doesn't lead it to; and a keep check can escape its empty folder by changing directory. A role that rewrites a file and its seal, or the record, its chain and the seal's copy of the newest hash together, isn't detected (`test_known_gap_a_full_forgery_gets_through`). Only a seal kept out of the agents' reach, a separate trusted process, closes this. The user chose not to add one (setup ease).
- **Approvals are a question and a yes, not the meaning of the yes.** The helper knows which action it asked about and that a later message reads as a yes; it can't know the user was answering that question rather than another one asked at the same time. The yes check is word lists in English and Indonesian: a yes in other words ("let's roll") is refused and asked again, and a yes word in a message that means something else can count. A deferral ("ok later", "ok nanti", "besok aja") never counts since 0.4.18; "Save for later" counts only as the answer to the spec question. Trust add isn't checked (it often runs in a terminal before the project has a `.cupid/` folder). With no record at all (a Claude Code without the hook) approvals are allowed and logged as unchecked. Records from before 0.4.17 have no hashes; their lines never answer a question.
- **No sandbox for checks by default.** Checks run as the user, with a short environment. Claude Code's sandbox is an opt-in setting since 0.4.13 (doctor checks it); it doesn't run on native Windows and hasn't been tried on a live run, so it stays off by default.
- **Test's judgment.** The helper proves what ran and what it printed; it can't prove Test reviewed honestly. Executable checks and red-first keep that judgment small.
