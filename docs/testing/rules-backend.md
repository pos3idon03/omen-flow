# Rules of the servers, and the tests that prove them

A name is that of a test file without `test_`, then of its tests without `test_`. Backend tests are in
`workflow-builder-backend/tests/`, in the folder of their area. The others say so: `gateway` is `auth-gateway/tests/`,
`reader` is `documents-reader/tests/`, `sandbox` is `sandbox-service/tests/`, `mcp` is `mcp-markitdown/tests/`. What a
person sees on a screen is in [rules-frontend.md](rules-frontend.md), and what only the real stack can show is in
[rules-e2e.md](rules-e2e.md).

Run them with `python -m pytest` in the folder of a service. The backend also needs `requirements-dev.txt`. The backend
test `the_list_of_rules` fails when a name in this list does not exist.

## Approvals and questions

| Rule | Test |
| --- | --- |
| Typed text never counts as the answer of a reviewer, whoever types it and wherever | `reviewer_required`: `a_typed_answer_is_refused`, `no_role_may_skip_the_reviewer`; `agent_approvals`: `typing_and_the_old_buttons_approve_nothing`; `every_way_to_run`: `typed_text_is_never_a_reviewers_answer` |
| The same in Slack and Telegram | `reviewer_required`: `a_bot_thread_answers_no_question_of_a_reviewer`; `the_sender_knows_that_a_reviewer_is_asked`: `a_yes_meanwhile_is_no_answer_and_starts_nothing` |
| Only members of the role, or an administrator, may answer | `answers_match_actions`: `only_the_right_people_may_answer`, `requests_without_a_role_are_listed_for_builders` |
| Only four words approve where the person who asked may answer by typing: approved, approve, yes, true | `answer_words`: `no_other_word_approves`; `words_and_secrets`: `only_the_four_words_alone_approve` |
| Approved by the shared Slack bot that asked, in its channel, and by no other bot or channel | `slack_approvals`: `personal_bot_cannot_approve`, `another_shared_bot_cannot_approve`, `a_click_from_another_slack_channel_is_refused`, `an_unsigned_click_is_refused` |
| A guard or a step with a channel that nobody knows waits for a reviewer | `unknown_channels`: `a_stored_question_waits_for_a_reviewer`, `a_typed_yes_does_not_pass_it` |
| The address of a page to read and a question to Google Maps leave for somebody else, so they wait behind a guard | `waiting_question_decides`: `an_address_waits_for_the_reviewer`; `google_maps`: `a_guarded_one_waits_because_the_question_leaves_for_google` |
| An answer belongs to one question: an old message, an old id or an old job answers nothing newer | `answers_match_actions`: `an_old_message_cannot_approve_a_newer_action`, `the_graph_itself_refuses_a_pause_that_ended`; `the_question_that_was_shown`: `a_text_never_answers_another_question` |
| One answer lets one call through, with the arguments that were shown | `each_call_is_asked`: `the_same_call_again_in_one_run_is_asked_again`, `arguments_that_differ_from_the_question_do_not_run`, `two_calls_in_one_turn_are_answered_one_by_one` |
| A tool name that a model gets wrong is never corrected: nothing else runs in its place, however alike it is spelled | `unknown_tools`: `a_name_that_is_spelled_like_another_tool_does_not_run_that_tool`, `nor_in_the_playground` |
| A call that waits behind a guarded one is looked at again before it runs: one that got a guard is asked about, and one that its member may not make, or that an older version stored, does not run | `queued_calls`: `a_tool_that_the_member_lacks_never_runs_behind_a_guarded_one`, `nor_does_one_whose_toolkit_is_back_after_the_question`, `a_queued_call_that_the_member_may_make_runs_once`, `a_guarded_one_is_asked_about`, `one_that_got_a_guard_while_it_waited_is_asked_about_and_the_rest_waits_on`, `a_call_queued_by_an_older_version_does_not_run`, `nor_does_one_that_whoever_asked_may_not_use`, `unknown_tools_are_answered_at_once_and_each_call_once` |
| The first answer wins, in Slack or in the app, also when both come at once | `slack_approvals`: `second_click_changes_nothing`, `an_answer_in_the_app_wins_over_a_later_click`, `answers_that_both_saw_it_pending_queue_one_resume` |
| It also wins when its step failed afterwards | `an_answered_question_takes_no_second_answer`: `the_worker_refuses_the_second_one` |
| An approved action never runs twice: not after an error, a crash, a repeated job, or typed text | `every_way_to_run`: `an_approved_action_whose_step_failed_never_runs_again`, `an_approved_action_that_was_cut_off_never_runs_again`; `typed_text_after_a_crash`: `an_action_that_ran_is_not_repeated`; `the_graph_repeats_no_action`; `resume_restarts`: `a_retried_resume_is_recorded_as_failed_and_not_run` |
| The process may die between any two steps of an approval: the answer is kept, and nothing runs twice | `answers_match_actions`: `a_crash_before_queueing_is_repaired`, `a_restart_before_the_resume_began_continues`, `a_restart_after_the_resume_began_is_recorded`; `a_failed_action_ends_the_request`: `killed_while_the_action_ran`, `killed_before_the_answer_was_stored`, `killed_after_the_step_failed` |
| An answer that was lost with the queue or the database is found and carried out | `failed_and_lost_answers`: `a_queued_answer_whose_job_is_gone_is_queued_again`; `answers_match_actions`: `a_lost_queue_reply_keeps_the_decision`, `a_lost_database_reply_is_repaired` |
| A question that nobody was asked is asked within a minute | `nobody_asked`: `a_question_without_an_approval_is_asked_once`, `a_failure_to_ask_is_tried_again` |
| After a failed action nothing else of that moment can be approved | `a_failed_action_ends_the_request`: `nobody_is_asked_about_the_other_one`, `the_answer_is_refused_and_says_why` |
| Who reviews sees the whole action. What is cut can be rejected, never approved: in the app, in Slack, by typing, in the worker | `only_what_is_shown`: `it_cannot_be_approved_in_the_app`, `slack_cannot_approve_what_it_cuts`, `it_cannot_be_approved_by_typing`, `the_worker_refuses_it_too`; `words_and_secrets`: `what_is_cut_says_so_and_can_not_be_approved` |
| A value of an argument cannot pretend to be another argument or hide characters | `answers_match_actions`: `a_value_cannot_pretend_to_be_another_argument`; `words_and_secrets`: `each_argument_is_one_line_and_nothing_in_it_is_invisible` |
| Secrets are masked in channels, each by name. A masked object or list cannot be approved there | `only_what_is_shown`: `a_name_with_such_a_word_is_masked`, `slack_cannot_approve_what_it_hides`; `words_and_secrets`: `a_secret_is_never_shown_and_never_left_out_silently` |
| Text of a person or a model does nothing in Slack: no mention, no link, no layout | `slack_approvals`: `outside_text_is_escaped_and_not_parsed`; `slack_restarts`: `replies_are_escaped` |
| Any text reaches its reviewer: emoji, other scripts, HTML, NUL, 40,000 characters | `odd_texts`: `in_an_action`, `in_a_request` |
| When an action may be partly done, the next question and every stop say so | `failed_and_lost_answers`: `a_kept_rejection_is_used_again_and_the_text_is_not`; `a_stopped_run_never_acts`: `the_next_run_and_the_user_are_told_what_may_be_partly_done`; `a_stop_tells_the_sender_too` |
| While the store of the questions is down nothing is answered, lost or called gone | `compiled_without_a_store`: `the_question_stands_and_can_be_answered_afterwards`; `the_question_that_was_shown`: `a_store_that_is_down_does_not_end_the_question`; `last_gaps_of_stop`: `an_answer_is_refused_for_now_while_the_store_is_down` |
| An answer that the graph refuses leaves an end in the activity log | `a_refused_answer_leaves_an_end`: `an_approval`, `an_approved_tool_that_is_gone` |
| Every tool of a guarded skill asks, except the app's own on a list of exact names | `tools_that_do_not_ask`: `the_listed_tools_do_not_ask_and_only_from_their_own_source`, `without_knowing_the_source_a_listed_name_asks` |
| A changed, removed or unreadable guard never opens the gate for what already waits | `waiting_question_decides`: `the_answer_counts_when_the_guard_was_removed`, `a_tool_that_could_not_be_loaded_keeps_the_question`, `so_does_one_of_a_server_that_somebody_added` |
| The test areas of the builder ask nobody, so they run no tool that needs a reviewer in any saved agent or workflow: not by its name, its toolkit or another entry of its server | `areas_without_a_reviewer`: `a_guarded_tool_is_not_run`, `a_guard_holds_for_every_tool_of_its_toolkit`, `a_guard_holds_for_another_entry_of_the_same_server`, `a_bundled_tool_is_known_by_the_name_that_agents_use`, `a_tool_without_a_guard_runs` |
| The instruction test and the guards agree on which tools belong to a bundled service | `the_instruction_test`: `a_source_that_agents_do_not_know_is_no_bundled_service` |
| Agents learn nothing from a playground session in which a tool was not run for want of a reviewer | `areas_without_a_reviewer`: `agents_learn_nothing_from_a_playground_that_refused_a_tool` |
| While the settings of the guards cannot be read, the test areas run no tool | `areas_without_a_reviewer`: `nothing_runs_while_the_settings_cannot_be_read`, `a_guard_beyond_the_first_thousand_rows_counts` |
| A toolkit that comes back after its guard could not be made is not used without it | `tools_that_do_not_ask`: `a_guarded_toolkit_does_not_come_back_without_its_guard` |
| Agents ask in every mode: workflow, own chat, plan, deep agent and its subagents | `agent_approvals`: `a_guarded_call_makes_an_approval_and_the_chat_says_it_waits`; `plans_ask`: `a_guarded_step_stops_the_plan_and_says_why`; `deep_mode_asks`: `a_subagent_asks_too` |
| The answer about a tool that keeps failing is advice and lets nothing through | `each_call_is_asked`: `the_answer_about_a_failing_tool_is_guidance_and_grants_nothing` |
| The server does not start with a version of LangGraph that it was not checked with | `failed_and_lost_answers`: `neither_program_starts_with_another_library`, `the_library_versions_are_pinned` |
| Old rows, and requests of older apps without the new fields, approve nothing by accident | `only_what_is_shown`: `an_old_row_without_any_of_the_new_fields`; `the_question_that_was_shown`: `any_other_text_is_no_answer_to_an_unseen_action` |

## Who may do what

The decision for every route of the app is the table in `who_may_use_each_route`. It is compared with the routes that the
app really has, so a new route without a decision fails there.

| Rule | Test |
| --- | --- |
| Every route has one decision: public, anyone, own, builder or admin | `who_may_use_each_route`: `every_route_has_a_decision_and_every_decision_a_route`, `no_route_is_in_the_table_twice` |
| A lower role is refused and changes nothing, and the right one is let in | `who_may_use_each_route`: `a_lower_role_is_refused_and_changes_nothing`, `the_role_of_the_table_is_let_in` |
| Without a valid sign-in there is nothing but the public routes | `who_may_use_each_route`: `without_a_valid_sign_in_there_is_nothing`; `removed_routes`: `public_prefixes_hold_no_removed_routes` |
| What counts for everybody is changed by Builders only | `who_may_change_workflows`: `only_builders_change_or_run_tools_prompts_and_grants`; `who_may_use_each_route`: `what_changes_something_is_not_for_anyone` |
| Only an Admin changes who reviews | `who_may_change_workflows`: `a_builder_cannot_change_reviewers`, `an_admin_can` |
| A run, a conversation, a plan and a thread belong to who started them. Others get the answer for an id that does not exist | `conversation_owners`: `others_get_the_answer_for_an_id_that_does_not_exist`, `others_do_not_find_a_plan`, `others_do_not_find_a_run`, `nothing_starts_on_the_thread_of_somebody_else`, `two_people_never_both_get_a_thread` |
| An Admin finds them, and does not become their owner | `conversation_owners`: `the_owner_and_administrators_may`, `an_admin_who_writes_in_a_conversation_does_not_take_it` |
| While nobody can tell whom something belongs to, nobody gets it | `conversation_owners`: `nothing_is_given_away_while_the_store_is_down` |
| Below a Builder an agent needs a grant, also in a plan | `who_may_use_an_agent`: `an_agent_without_a_grant_does_not_start`, `a_plan_offers_no_agent_to_somebody_without_a_grant` |
| Only Builders read memories and what people write to bots | `who_may_read_the_memories`: `a_viewer_can_neither_read_nor_change_them`; `who_reads_bot_messages`: `only_builders_read_the_messages_of_bots` |
| An id that is none is not found, and no route breaks | `ids_that_are_none`: `none_of_them_breaks` |
| The same name twice is a conflict with a sentence, without the text of the database | `names_that_exist_once`: `the_same_name_twice_is_refused`, `an_agent_is_granted_once` |
| A refusal has a code beside its sentence | `codes_of_refusals`: `each_has_its_code`, `a_route_passes_on_every_code` |
| Routes of removed features are gone | `removed_routes`: `removed_get_routes_are_gone`, `removed_post_routes_are_gone` |

## Runs, stop and restart

| Rule | Test |
| --- | --- |
| A conversation has one run at a time, whichever process works on it | `one_run_at_a_time`: `the_holder_is_alone_and_frees_the_thread`, `only_the_owner_releases`, `a_run_that_lost_the_thread_is_stopped` |
| A crashed run blocks its conversation for a minute at most | `one_run_at_a_time`: `a_crashed_run_blocks_for_a_minute_at_most` |
| Without Redis nothing runs, and nobody is told otherwise | `one_run_at_a_time`: `without_redis_nothing_runs`; `a_stopped_run_never_acts`: `without_redis_no_route_claims_success` |
| After "stopped" nothing of that run acts, asks or answers | `a_stopped_run_never_acts`: `an_answer_in_preparation_does_not_survive_the_stop`, `a_queued_answer_is_not_taken_for_a_new_request`, `no_message_goes_to_the_reviewer_of_a_run_that_was_just_stopped`; `stop_ends_the_question` |
| A stop says how it ended, as a value that the screens compare | `outcome_of_a_stop`: `the_values_are_fixed`, `every_route_passes_every_outcome_on` |
| A stop leaves newer runs and questions alone | `a_stopped_run_never_acts`: `stopping_an_old_answer_leaves_a_newer_question_alone` |
| A worker that shuts down, or a reader that leaves, loses no question and no answer | `stop_and_shutdown`; `agent_approvals`: `a_client_that_leaves_while_the_agent_asks_loses_nothing` |
| Two that write about the same answer or plan at once: no mark is lost | `two_writers_lose_no_mark`: `the_start_keeps_the_mark_of_another`, `a_stop_of_a_plan_is_not_lost_to_another_writer` |
| Each run ends on record once: done, stopped, failed, at its limit | `unfinished_runs`: `the_limit_is_recorded_whatever_the_app_called`, `a_cancel_after_the_end_adds_no_second_one`; `run_ids`: `an_end_on_record_is_not_recorded_again` |
| The screen that follows a run hears that its question was closed, and no end that is none | `closed_questions_reach_the_screen`: `a_stop_is_told_once`, `a_run_at_work_is_not_called_ended` |
| A request gets an answer of its own, never an earlier one | `no_old_answer`: `each_request_without_a_plan_gets_an_answer_of_its_own` |
| A condition chooses the next step. A name that a model made up leads nowhere | `where_a_run_goes_next`: `a_word_in_the_last_message`, `the_supervisor_can_only_name_its_own_agents` |
| A tool that is slow, down or answers nonsense holds up no other, and the agent is told | `tools_that_fail`: `one_that_fails_or_hangs_holds_up_no_other`, `whatever_it_answers_is_a_text`, `a_long_answer_says_that_it_was_cut` |
| Without a model, or with a blank name, it is the primary one of the settings that is asked, for an agent, for what a reviewer reads and for a long template. Another choice there counts from the next run on | `the_model_in_use`: `without_a_model_it_is_the_primary_one_which_is_not_its_own_fallback`; `the_primary_model_stands_in`: `what_a_reviewer_reads_is_laid_out_by_the_primary_model`, `a_long_template_is_summed_up_by_the_primary_model`, `a_blank_name_is_no_model`, `another_primary_model_is_used_from_the_next_run_on` |
| When that model fails, the reviewer reads the text as it is and a template stays whole | `the_primary_model_stands_in`: `the_reviewer_reads_it_as_it_is_when_that_model_fails`, `and_when_it_cannot_be_used`, `the_template_stays_whole_when_that_model` |
| Without an embedding model in the settings no vendor is asked. A run goes on with the pinned memories alone, none is made or changed, and who writes one is told to choose a model | `without_an_embedding_model`: `a_run_goes_on_without_memories`, `what_a_person_pinned_needs_no_model`, `nothing_is_made_of_a_run`, `what_is_there_stays_as_it_is`, `who_writes_one_is_told_what_to_do` |
| Many memories become a few, and none is lost: the old ones go only when all the new ones are stored, and what stays twice is merged the next time | `merging_memories`: `the_merged_ones_take_the_place_of_the_old`, `when_the_new_ones_cannot_be_stored_the_old_stay`, `when_only_some_are_stored_the_old_stay`, `when_the_old_cannot_be_deleted_the_next_time_merges_both`, `however_many_the_old_ones_are_deleted` |
| What a person pinned or wrote is never merged, changed or deleted by this, and starts none | `merging_memories`: `what_a_person_pinned_or_wrote_stays_as_it_is`, `so_does_one_that_a_person_changes_meanwhile`, `a_run_starts_no_merging_for_those_of_a_person` |
| Runs that end together start one merging, and two that overlap lose nothing | `merging_memories`: `a_run_starts_it_once_for_many_others`, `two_at_once_lose_none` |
| The notes about a tool are made tidy by the primary model. Where the guard for personal data would change them they stay, and it says so | `instructions_made_tidy`: `the_primary_model_does_it`, `with_personal_data_the_guard_lets_nobody_rewrite_them` |
| A model of any vendor gets the same help with a call that cannot be read, an empty answer and a failure that passes | `any_vendor`: `a_call_that_cannot_be_read_is_asked_for_again`, `gemini_is_also_told_of_a_broken_call_that_litellm_makes_an_error_of`, `an_empty_answer_is_asked_for_again_with_shorter_tool_results`, `a_failure_that_passes_is_tried_again` |
| When a model fails the next one is asked, and nothing of the error is logged but its kind | `any_vendor`: `after_three_broken_calls_another_model_is_asked`, `a_model_that_stays_empty_is_replaced_or_fails`, `a_failure_that_stays_goes_to_the_next_model_at_once_and_no_text_to_the_log` |
| When all models fail the step has failed, and an error that says why is preferred to an empty answer | `any_vendor`: `when_all_fail_an_error_tells_more_than_an_empty_answer`; `unknown_tools`: `a_step_whose_model_says_nothing_has_failed`, `a_second_attempt_that_breaks_off_after_a_tool_has_failed_too`, `the_playground_says_so_in_words_for_a_person` |
| A failed agent says which tools have run, so that the supervisor does not repeat them | `unknown_tools`: `a_step_whose_model_says_nothing_has_failed`, `what_ran_before_a_pause_is_there_once`, `a_call_that_broke_off_is_answered_too`, `a_second_attempt_that_fails_forgets_no_tool_of_either`, `nor_when_the_third_breaks_off` |
| An agent that falls silent after a nudge whose tool has run has failed | `unknown_tools`: `an_agent_that_falls_silent_after_a_nudge_has_failed` |
| Each model gets the conversation in the form of its own vendor, also as a fallback of another one | `any_vendor`: `a_gemini_fallback_of_openai_gets_the_messages_as_gemini_takes_them`, `an_anthropic_fallback_of_gemini_gets_the_picture_and_not_its_address`, `in_an_agent_each_model_gets_the_stored_messages_in_its_own_form`, `the_deep_mode_gets_the_messages_in_the_form_of_its_model`, `a_fallback_of_the_supervisor_gets_the_messages_in_its_own_form` |
| An unknown tool costs one call of the model, and no other model is asked. Only when Gemini itself refuses the call is it asked again with the names | `unknown_tools`: `an_unknown_tool_costs_one_call_of_the_model`, `when_gemini_itself_refuses_the_call_it_is_told_the_names_and_no_other_model_is_asked`, `when_it_refuses_a_call_without_saying_which_another_model_is_asked` |
| A model of any vendor is told that a tool does not exist and which it has, and goes on until the limit of its agent | `unknown_tools`: `it_is_told_which_tools_it_has_and_goes_on`, `an_agent_that_keeps_calling_unknown_tools_goes_on_until_its_limit`, `gemini_is_told_after_the_results_of_its_other_calls` |
| Only this sentence of the app reaches Gemini as a message of the user: no answer of a tool, nothing told to another agent, and not past the guard for personal data | `unknown_tools`: `what_a_tool_has_answered_never_becomes_a_word_of_the_user`, `a_name_that_is_a_sentence_is_not_repeated`, `gemini_is_not_told_what_another_agent_was_told`, `the_guard_for_personal_data_reads_what_gemini_is_told` |
| The model of a team knows all its tools. What a member may use decides what runs and who is asked | `unknown_tools`: `a_member_is_not_refused_a_tool_that_its_model_was_offered` |
| What is printed of a fallback model does not hold its key | `any_vendor`: `the_key_of_a_fallback_is_not_in_what_is_printed_of_it` |
| Only the adapters in `llm_compat` name a vendor or import its library. Who else may is on a list with the reason | `only_the_adapters_know_a_vendor`: `no_other_code_names_a_vendor`, `such_code_is_found`, `a_permission_that_is_no_longer_needed_is_found` |
| Vertex AI is asked with a key at Google AI Studio, without one at its location, and through LiteLLM when Google's library fails | `any_vendor`: `vertex_is_asked_through_the_library_of_google`, `vertex_is_asked_through_litellm_when_that_library_fails`, `a_direct_call_names_the_model_by_its_key` |
| The guard for personal data also holds for a fallback model, with a picture as well as its address | `personal_data_stays_here`: `a_fallback_gets_no_picture_either_nor_its_address` |
| A reply is one text with its images beside it. The signed thinking that a vendor wants back goes back | `any_vendor`: `a_reply_is_one_text_with_its_images_beside_it_and_without_thinking`, `the_signed_thinking_of_anthropic_goes_back_with_its_tool_call` |
| A log that is down does not make a done action look undone | `tools_that_fail`: `a_log_that_is_down_does_not_make_a_done_action_fail`; `history_failures` |
| A workflow whose tool was deleted still runs | `missing_tools`: `agent_node_runs_when_its_only_tool_is_gone` |
| So does an agent that names a built-in tool that the app no longer has, and settings that guard one can be saved | `tools_the_app_runs`: `an_agent_works_without_a_tool_that_is_gone`, `settings_that_guard_one_can_be_saved` |
| A tool of an agent that is written wrongly does not break it | `tools_the_app_runs`: `a_tool_that_is_written_wrongly_does_not_break_the_agent` |
| An agent whose Google Maps has no key, or one that cannot be sent, works without it. It begins by saying so, gives nothing from memory as if it was looked up, and does not get the manual of the tool | `google_maps`: `an_agent_without_the_key_works_and_can_say_why`, `with_the_key_it_reads_the_manual`, `a_key_that_no_header_can_hold_is_not_quoted` |
| The comparison of models says which chosen tool was not used because it is not configured | `areas_without_a_reviewer`: `the_comparison_says_which_tool_was_not_used` |
| What somebody writes about a built-in tool is what its agents read, and an emptied text is sent to none | `edited_instructions`: `an_edited_text_reaches_the_agent`, `an_emptied_text_sends_none`, `the_shipped_text_is_used_until_somebody_edits_it` |
| The shipped governance policy names the real tools of the sandbox, and its rule lets an agent with the capability use them. Nothing hands the calls of agents to the policy yet | `the_shipped_policy`: `code_runs_only_with_the_capability` |
| A long text that was made to keep the worker busy is read at once | `patterns`: `a_long_text_is_read_at_once`; `unfinished_runs`: `a_long_message_is_read_at_once` |
| A queue that is full or down is refused with a sentence | `a_queue_that_is_down`: `it_is_not_described`; `answers_match_actions`: `a_full_queue_opens_the_request_again` |
| With the guard for personal data the model gets none of it, also beside a picture | `personal_data_stays_here`: `the_model_never_gets_it`, `one_that_looks_like_two_kinds_leaves_no_rest`, `also_with_a_picture_and_after_tools_were_bound` |
| Live Runs shows every open run once, also those from Slack and Telegram, and can stop them | `live_runs`: `all_runs_are_there_above_a_thousand_records`, `a_thread_is_what_its_newest_record_says`, `a_run_from_a_channel_is_shown_and_stopped` |
| A stop is the last that the app hears of a run, also when its question is being told just then | `every_way_to_run`: `a_run_from_its_start` |
| Planning has an end on record, also when the browser was closed meanwhile | `planning_ends`: `a_browser_that_closes_while_it_thinks_leaves_an_end`, `one_that_closes_between_two_events_does_too` |
| The limit of a workflow is one number, with one default | `unfinished_runs`: `the_limit_of_a_workflow_is_one_number` |

## Plans

| Rule | Test |
| --- | --- |
| Every step runs once, with its own task, and gets the results that it needs | `every_step_of_a_plan`: `independent_steps_of_one_agent_all_run`, `a_step_waits_for_all_it_needs_and_gets_the_result_of_each`, `a_step_gets_nothing_that_was_for_another_step` |
| Only a step that ran is called done | `every_step_of_a_plan`: `an_agent_that_cannot_start_does_not_pass_with_its_last_result` |
| A step of a plan that failed is told, saved and counted as failed, and the next step knows | `every_way_to_run_a_plan`: `a_step_that_failed_is_a_failed_step` |
| A new plan says which open steps it replaces. The app guesses nothing | `a_new_plan_names_what_it_replaces`: `two_answers_that_do_not_say_it_leave_the_open_steps_as_they_were`, `the_words_of_a_step_decide_nothing` |
| What was not carried out is named by the app at the end | `what_was_not_carried_out`: `the_app_names_the_open_steps`, `so_does_a_channel` |
| A plan that waits for a reviewer goes on after the answer, also hours later | `plans_ask`: `the_answer_ends_the_step_and_the_plan_goes_on`, `a_plan_that_still_waits_after_hours_goes_on` |
| A stopped plan stays stopped, and takes no answer | `a_stopped_plan_stays_stopped`: `a_stop_while_the_step_asks_ends_the_plan`, `an_answer_to_a_stopped_plan_is_refused` |
| A job that goes on with a plan is repeated only when nothing of it had begun | `plan_resume_tries`: `cut_off_before_it_began_it_runs_again`, `cut_off_after_it_began_it_is_only_recorded` |
| Every request begins a plan of its own | `follow_up_requests`: `a_follow_up_request_does_all_its_steps` |
| The planner of agents knows a tool by its name and by its source, so a tool that was ticked is in the prompt | `the_planner_knows_a_tool_by_both_names`: `what_the_model_recommends_gets_the_name_of_the_app`, `the_tool_that_was_ticked_is_in_the_prompt` |

## What an agent is given, and what it reports

| Rule | Test |
| --- | --- |
| The parts of an agent's prompt have one order, and each is there once | `what_an_agent_is_given`: `the_parts_of_the_prompt_have_this_order_and_each_is_there_once`, `an_agent_that_only_reads_is_told_so_and_none_gets_an_empty_part` |
| An agent works on the task of its node, then of its name, then its own, and sees of the conversation what its input mode says | `what_an_agent_is_given`: `the_task_is_that_of_its_node_then_of_its_name_then_its_own`, `what_it_sees_of_the_conversation`, `files_of_earlier_agents_come_with_the_task_unless_it_already_names_files` |
| A model for images gets the request alone, unless the plan gives it several pictures | `what_an_agent_is_given`: `an_image_model_gets_the_request_alone_unless_the_plan_gives_it_several_pictures` |
| The limit of an agent counts within one request, and not for the steps of a plan | `what_an_agent_is_given`: `the_limit_of_an_agent_counts_within_one_request_and_not_for_the_steps_of_a_plan` |
| An agent that has no tool at all, as its own could not be loaded, does not begin. With one for this run it does, and so does a debate or an agent that runs code | `what_an_agent_is_given`: `an_agent_without_any_of_its_tools_does_not_begin`, `with_one_of_them_it_begins_also_when_all_of_its_own_are_missing`, `files_of_the_user_are_kept_when_it_does_not_begin`, `one_whose_only_toolkit_is_a_server_that_somebody_added_does_not_begin_without_it`; `tools_the_app_runs`: `an_agent_does_not_begin_when_its_only_server_is_down`; `manuals_of_the_tools`: `none_is_left_in_the_conversation_when_no_tool_loads_after_a_pause` |
| An agent is told which of its toolkits are missing, by name alone, and must not claim that it uses them. What was done with them before stays done, and of a call that broke off it is told that nobody knows | `what_an_agent_is_given`: `it_is_told_which_of_its_toolkits_are_missing`, `it_is_not_told_so_when_all_are_there`, `a_missing_toolkit_has_the_name_that_people_gave_it`, `what_was_done_with_a_toolkit_that_is_missing_now_stays_done`, `a_call_that_broke_off_is_not_taken_for_one_that_never_ran`, `only_a_call_that_certainly_did_not_run_is_left_out` |
| The manual of a toolkit is in the prompt when the task needs it or when it is a server added by its address, and else once from its first result on, in each mode and attempt, also after a pause, for a fallback model and in a subagent | `manuals_of_the_tools`: `a_manual_comes_with_the_first_result_of_its_toolkit_and_only_once`, `one_that_is_in_the_prompt_does_not_come_again`, `a_step_of_a_plan_has_the_manual_that_it_needs_from_the_beginning`, `nobody_gets_the_manual_of_a_tool_that_is_not_theirs`, `it_comes_after_a_pause_too_and_not_for_a_call_that_was_rejected`, `an_agent_that_breaks_off_after_a_manual_has_failed`, `two_toolkits_that_are_used_at_once_bring_both_manuals`, `a_name_that_two_toolkits_have_brings_the_manual_of_the_one_whose_tool_it_is`, `a_server_that_somebody_added_tells_its_rules_from_the_beginning`, `a_fallback_model_gets_them_too`, `it_is_still_there_when_the_app_asks_for_a_better_answer`, `a_subagent_of_a_deep_agent_gets_them_too` |
| A manual is only in the one system message of a call of the model: not in the conversation, not for the guard for personal data, not after a result, it hides no reminder, and it cannot leave its frame | `manuals_of_the_tools`: `after_a_pause_in_a_later_step_those_of_all_steps_are_there_once`, `the_guard_for_personal_data_does_not_stop_an_agent_for_a_manual`, `a_manual_does_not_hide_the_reminder_to_save_what_was_read`, `a_call_without_a_system_message_gets_one`, `a_manual_cannot_leave_its_frame`, `a_later_step_of_a_plan_has_the_prompt_the_earlier_results_and_the_manual_in_one_message` |
| Each side of a debate gets the prompt of the agent, and what the other said through the guard for personal data | `both_attempts_in_each_mode`: `each_side_of_a_debate_knows_what_the_agent_is_for_in_each_round`, `what_one_side_says_gets_to_the_other_through_the_guard` |
| After a round of tools an agent tries as often to go on as "Max LLM Retries" says, repeats no tool, and does not get back the pages that were put away | `both_attempts_in_each_mode`: `an_agent_tries_as_often_as_it_is_set_to_after_broken_calls`, `the_last_attempt_counts_and_each_is_told_what_is_done`, `another_error_in_a_further_attempt_ends_the_work`, `a_fallback_model_that_fails_otherwise_does_not_end_the_attempts`, `pages_that_were_put_away_do_not_come_back_in_a_further_attempt` |
| Tools for the files and knowledge of one run are there for that run alone, and are mocks in a simulation | `what_an_agent_is_given`: `each_call_of_the_model_knows_the_tools_of_this_run_and_only_the_first_is_made_to_use_one`, `in_a_simulation_they_are_mocks_and_nothing_is_searched_or_read`, `a_tool_of_a_new_kind_is_a_mock_in_a_simulation_too`, `markitdown_does_not_come_back_past_its_reviewer` |
| What is kept of an agent shows neither its key nor its prompt when it is printed | `what_an_agent_is_given`: `what_is_kept_of_an_agent_does_not_show_its_key_or_its_prompt` |
| In each mode a second attempt gets the same prompt, messages and settings, and what to do better | `both_attempts_in_each_mode`: `the_second_attempt_gets_the_same_prompt_and_messages_and_what_to_do_better`, `gemini_gets_both_attempts_in_its_own_form`, `what_only_the_first_attempt_has` |
| An agent is sent back only so often, also over a pause, and never after a rejection | `both_attempts_in_each_mode`: `as_many_attempts_as_the_server_allows`, `a_pause_gives_no_further_attempts`, `an_agent_whose_action_was_rejected_is_not_sent_back` |
| The app itself does not repeat a write that may have gone through: not in a second attempt, by the check of the answer, or by an evaluator. One that was certainly refused may be repeated, and a read too. A model can still call a tool again: it is only told to check first | `nothing_is_done_twice`: `a_write_whose_outcome_is_not_known_is_not_tried_again`, `one_that_was_clearly_refused_may_be_tried_again`, `a_read_that_broke_off_may_be_tried_again_too`, `the_last_attempt_too_has_not_failed_when_its_write_may_be_done`, `the_check_of_the_answer_does_not_send_it_back_either`, `the_evaluators_do_not_have_it_done_again`, `what_a_result_without_a_mark_says`, `the_same_call_that_worked_in_the_end_leaves_no_doubt` |
| When nobody knows whether something was done, the person reads that it must be checked (with JSON only the feedback has it), and the supervisor, the next step and the model are told too | `nothing_is_done_twice`: `the_person_is_told_also_when_the_judge_is_content_and_when_another_write_is_done`, `one_that_failed_afterwards_tells_it_too`, `json_stays_json`, `the_supervisor_is_told_not_to_begin_again`, `a_new_plan_after_a_failure_is_told_what_is_done`, `the_next_step_and_the_next_member_are_told`, `the_model_is_told_to_check_first_after_a_write_and_to_try_again_after_a_read`, `the_rules_that_come_with_a_manual_say_it_too`, `a_write_that_was_refused_keeps_its_hint` |
| A deep agent that falls silent goes on from what it did, and what it did is never missing from its result | `nothing_is_done_twice`: `a_deep_agent_that_falls_silent_goes_on_from_what_it_did`, `one_that_did_nothing_begins_again_as_before`, `what_it_did_is_kept_when_the_second_one_is_silent_too`, `it_knows_what_the_tools_of_the_library_did_and_has_no_call_of_them`, `it_ends_with_a_word_of_the_user_when_no_own_result_is_last`, `the_second_one_gets_the_manuals_of_what_was_used`, `an_approved_action_is_done_once_when_the_second_one_asks_too`, `a_deep_agent_whose_tool_breaks_off_tells_what_it_did` |
| Neither the engine nor the run starts a step again once a tool in it that may change something has begun. One that only read may be | `what_is_certain_about_an_action`: `the_engine_runs_no_agent_again_that_has_begun_a_write`, `but_one_that_only_read`, `nor_one_that_was_cut_off_because_another_one_failed`, `the_price_of_an_answer_can_be_missing` |
| Also not after a pause for a reviewer, whatever the mode, and no question of another agent is left that would start it again. The same when the run is cancelled in the middle of it; one that had begun nothing keeps its question, and an approved action is asked again with a warning | `a_run_that_has_acted`: `the_question_of_another_agent_ends_with_it`, `a_run_that_is_cancelled_leaves_no_question_when_it_was_at_work`, `what_was_done_before_a_pause_is_not_done_again`, `nor_what_a_subagent_had_done_before_it_paused`, `nor_what_a_subagent_did_that_was_over_before_the_pause`, `the_own_files_of_a_deep_agent_stop_nothing`, `what_earlier_agents_have_done_stops_no_second_try`, `nor_do_results_that_it_is_given` |
| Who reads that a run failed which may have done something reads to check first, and not to try again: in the app, for a queued run and in a channel. A note about an approved action says more, so it stands alone | `a_run_that_has_acted`: `one_that_was_cut_off_while_it_sent_is_to_be_checked`, `a_second_try_that_acts_and_fails_is_the_one_that_is_told`, `a_channel_that_started_the_run_reads_it_too`, `and_one_that_answered_its_question`, `the_general_texts_say_to_check_too`, `the_note_about_an_approved_action_is_enough` |
| An error means that nothing was done only when all of it is a refusal from before the work. What an error is, is known by what it says, not by the word alone | `what_is_certain_about_an_action`: `a_text_is_a_refusal_only_when_all_of_it_is_one`, `the_status_of_an_answer_says_whether_it_came_before_the_work`, `what_is_an_error`, `the_marks_of_older_conversations_are_still_read`, `the_error_of_an_mcp_server_is_no_success`, `an_error_inside_the_work_is_no_refusal_of_the_arguments` |
| What changes nothing outside brings no notice: reading, the agent's own files, a failed document tool, wrong arguments, an invented tool, and one of which its server says that it only reads. That claim spares only the notice: the app still does not run the tool again. A server cannot say that its tool is one of ours | `what_is_certain_about_an_action`: `what_changes_nothing_outside`, `the_word_of_a_server_that_a_tool_only_reads`, `one_that_times_out_brings_no_notice`, `nor_one_inside_a_subagent`, `but_it_is_not_run_again_by_the_word_of_its_server`, `a_server_cannot_say_that_its_tool_is_one_of_ours`, `a_document_tool_of_ours_that_fails_brings_no_notice`, `wrong_arguments_stop_no_second_attempt`, `what_the_library_refuses_and_what_the_agent_then_does_right_leaves_no_notice`, `an_invented_name_is_told_to_nobody_also_when_the_turn_breaks_off`, `an_agent_that_only_looked_around_may_be_sent_back` |
| A name that says it writes counts as writing, also when it begins with a word of reading, and so does any word after "and" or "or" that is not one of reading. Only for what a run did, not for approvals | `what_is_certain_about_an_action`: `what_may_change_something` |
| What a subagent or a blocked answer leaves in doubt is told all the same, and a doubt that is gone is not | `what_is_certain_about_an_action`: `a_doubt_inside_a_subagent_reaches_the_person`, `a_subagent_that_breaks_off_is_named_by_what_it_had_begun`, `one_that_only_read_brings_no_notice_when_it_breaks_off`, `a_doubt_in_a_subagent_outlives_a_pause`, `a_blocked_answer_hides_nothing_that_was_done`, `what_a_blocked_answer_was_made_of_goes_too`, `a_doubt_that_a_later_step_removed_is_gone`, `a_page_can_forge_no_notice` |
| The notice is, once, also in the chat, its history, the test of a node and the closing text, and nobody reads "try again" next to it | `what_is_certain_about_an_action`: `the_chat_of_an_agent_tells_it_in_the_stream_and_in_the_history`, `a_notice_is_told_once`, `also_when_the_last_model_of_a_plan_repeats_it`, `who_failed_after_an_action_does_not_say_to_try_again`, `the_test_of_a_node_tells_it_too`, `the_writer_at_the_end_tells_what_is_still_in_doubt`, `nobody_is_told_to_try_again_what_may_be_done`, `no_text_about_a_run_that_was_cut_off_says_to_try_again` |
| The evaluators and the supervisor judge an agent only by what it did itself | `what_is_certain_about_an_action`: `the_supervisor_is_told_to_try_again_only_about_the_agent_that_failed`, `the_supervisor_knows_what_a_failed_agent_has_done`, `the_evaluator_of_a_row_counts_only_what_its_own_agent_did`, `both_evaluators_give_the_same_reason`, `the_reason_of_the_judge_is_kept_when_nothing_may_be_done_again`, `and_the_others_read_it` |
| The second attempt of a deep agent asks no reviewer and does not act | `both_attempts_in_each_mode`: `the_second_attempt_of_a_deep_agent_asks_no_reviewer_and_does_not_act` |
| An agent reports its status, its lines in the activity log and its costs in order, also when it waits | `what_an_agent_reports`: `an_agent_that_is_done_says_so_step_by_step_and_what_it_cost`, `an_agent_that_waits_for_a_reviewer_rests_and_is_not_logged_as_done`, `a_run_that_is_stopped_while_the_agent_sums_up_keeps_the_short_form` |
| An agent rests when it is really done, also after a second attempt, when it failed and when it breaks off | `what_an_agent_reports`: `the_second_attempt_is_seen_too`, `an_agent_that_failed_rests_too`, `an_agent_that_breaks_off_does_not_seem_to_work_for_ever` |

## Slack, Telegram and pairing

| Rule | Test |
| --- | --- |
| Only Slack can call the webhook of a Slack bot: signed, within five minutes, over the bytes that came | `slack_events`: `unsigned_request_is_rejected`, `bad_signature_is_401`, `verification_uses_the_raw_bytes`; `slack_client`: `signature_edges` |
| Only Telegram can call that of a Telegram bot | `telegram_proves_itself`: `a_call_without_the_secret_is_refused` |
| A key of one kind of bot does not work for the other, nor one of a bot that is off | `slack_events`: `telegram_key_does_not_work_on_the_slack_route`, `inactive_channel_is_404` |
| The same event twice starts one run. One that could not be queued is taken the next time | `slack_events`: `mention_delivered_twice_starts_one_run`, `queue_failure_releases_the_key_and_returns_503`; `telegram`: `an_update_that_comes_twice_is_one_message` |
| A body that is too large is refused before it is read | `slack_events`: `oversized_body_is_refused_before_it_is_read` |
| A personal bot knows its owner by a code that works once, for a time, in a private chat | `pairing`: `a_code_works_once`, `an_old_code_does_not_work`, `a_code_counts_only_in_a_private_chat`, `wrong_codes_are_limited` |
| It answers nobody else | `pairing`: `a_stranger_gets_one_sentence_and_starts_nothing`, `a_queued_message_of_a_stranger_starts_nothing` |
| It starts only what its owner may run at that moment, and nothing when the gateway cannot say | `what_a_personal_bot_may_start`: `only_what_the_owner_may_run_is_offered`, `a_right_that_is_gone_between_the_offer_and_the_yes`, `nothing_is_offered_when_the_gateway_cannot_be_asked`; `owner_rights`: `without_a_clear_answer_nobody_may_do_anything`, `the_bot_of_an_unknown_user_may_run_nothing`; gateway `user_rights`: `an_unknown_user_is_not_found` |
| Without a workflow to run, a bot of any kind, personal or shared, answers with the General Assistant, which has only its seeded tools, in one conversation per sender, and says nothing of an error. The run of a shared bot reads only the files sent to that bot, and the next run without a bot none of them. Nobody can work out the id of such a conversation, and one that somebody else owns is not continued | `a_bot_without_workflows_still_answers`: `without_workflows_the_general_assistant_answers`, `a_shared_bot_without_workflows_answers_too`, `a_general_assistant_with_more_reach_is_not_used`, `when_the_assistant_fails_the_sender_gets_a_plain_sentence`, `after_a_question_of_the_assistant_the_next_message_is_answered`, `one_conversation_on_the_channel_is_one_conversation_with_the_assistant`, `the_run_of_a_shared_bot_reads_the_files_sent_to_that_bot`, `a_file_of_another_bot_is_still_refused`, `a_run_without_a_bot_does_not_read_the_files_of_the_bot_of_the_last_one`, `the_id_of_a_conversation_cannot_be_worked_out`, `a_conversation_that_somebody_else_took_is_not_continued`; `conversation_owners`: `nobody_takes_the_conversation_of_a_bot_before_it_begins`; `what_a_personal_bot_may_start`: `a_workflow_that_others_built_and_shared_is_run_and_not_the_assistant` |
| In a group only who asked can answer. Who cannot be told apart starts and answers nothing | `telegram_groups`: `another_member_answers_nothing`, `who_does_not_write_as_themselves_starts_and_answers_nothing` |
| With more than one open question an answer names its own by a code | `one_yes_for_one_action`: `a_bare_yes_never_approves_what_was_shown_with_a_code`, `a_yes_with_a_code_approves_exactly_that_one` |
| The sender sees the whole action before a yes can count | `the_sender_sees_the_action`: `the_question_shows_the_tool_and_all_arguments`, `what_does_not_fit_cannot_be_approved_there` |
| A result goes to the conversation that asked, once, wherever the answer was given | `run_origin`: `two_jobs_at_once_send_one_result`, `a_run_of_the_app_sends_nothing`; `own_conversation`: `the_result_of_another_persons_request_stays_in_the_app` |
| Every request from a channel ends with a text, and it holds no note of the app | `every_request_is_answered`: `a_run_with_notes_alone_says_that_it_is_done`; `only_replies_reach_a_channel`: `notes_of_the_agents_are_marked`, `a_failure_is_told_without_its_text` |
| A long text arrives whole and in order | `messages_files_addresses`: `the_parts_are_the_whole_text`, `slack_gets_all_of_it`, `telegram_gets_all_of_it` |
| One sender cannot use up the limit of a channel | `slack_restarts`: `one_sender_cannot_use_up_the_channel_limit` |
| A new token that does not work leaves the connection that works | `slack_activation`: `bad_replacement_token_keeps_the_working_connection`, `database_failure_deletes_the_new_bots_webhook_for_a_different_bot` |

## Secrets and keys

| Rule | Test |
| --- | --- |
| Tokens and signing secrets are stored encrypted and are never in an answer | `channel_secrets`: `token_is_encrypted_and_never_returned`, `reads_and_activate_never_return_the_token`, `422_does_not_echo_the_token_on_channels` |
| Nor in a log, with the address of a webhook | `channel_secrets`: `webhook_path_secret_is_masked_in_logs`, `failed_send_does_not_log_the_token`; `slack_activation`: `activation_logs_do_not_hold_secrets` |
| A saved key goes only to the address that it was saved for | `llm_routes`: `a_new_address_needs_the_key_again`, `a_key_is_not_copied_to_another_address`; `key_of_an_agents_model`: `the_key_of_a_model_found_by_its_name_is_not_used_elsewhere`; `key_of_the_ocr_model`: `the_key_of_another_vendor_never_goes_to_mistral`; `where_the_judges_ask`: `each_key_goes_only_to_its_own_address` |
| An address that somebody entered never gets a key of the server | `the_servers_own_key`: `a_chat_model`, `models_of_the_knowledge_stores_and_the_connection_test` |
| The key of an MCP server is in no error, answer or log | `keys_in_errors`: `loading_does_not_show_it`, `a_run_does_not_show_it` |
| What people write is not in the logs of the worker, nor is the text of an exception | `worker_logs`: `start_and_success_lines_hide_the_message`; `no_exception_text_in_the_logs`: `a_job_that_fails` |
| Without a good `ENCRYPTION_KEY` nothing is stored in the clear | `what_the_server_setup_promises`: `without_a_good_key_nothing_is_stored_in_the_clear`, `another_key_does_not_open_it` |
| The history of a tool holds no key and no address | `versions_of_prompts`: `the_history_of_a_tool_holds_no_key_and_no_address` |
| The key of an MCP server goes only to the address that it was saved for | `key_of_an_mcp_server`: `a_new_address_does_not_get_the_saved_key` |
| The headers and the environment variables of an MCP server are stored encrypted, and only their names are in an answer, for builders | `how_a_tool_is_reached`: `the_names_are_shown_and_the_values_are_encrypted`, `only_builders_see_the_command_and_the_names` |
| They go only to the address or the program that they were saved for. A new or changed variable counts as another program | `how_a_tool_is_reached`: `saved_values_do_not_go_elsewhere`, `a_new_variable_can_lead_to_another_program_so_the_others_are_asked_for_again` |
| They are in no error and no log, and a tool whose values cannot be read is not started without them | `mcp_over_sse`: `values_of_headers_stand_in_no_error_and_short_ones_go_only_as_words`; `mcp_by_a_command`: `what_the_tool_says_is_clean_and_starts_nothing_again`, `values_that_cannot_be_read_start_nothing` |
| The key of a built-in tool goes to its own server only. Nobody can change its address, its source or its way to sign in, and no other tool becomes a built-in one. A row that has another address is asked at Google all the same | `builtin_tools_keep_their_server`: `a_builtin_tool_keeps_its_address_its_source_and_its_way_to_sign_in`, `a_server_with_a_key_becomes_no_builtin_tool_nor_the_reverse`, `none_is_made_with_an_address`, `going_back_to_an_old_version_brings_only_texts`, `a_row_that_already_has_another_address_is_asked_at_google_only` |
| The text of an unexpected error is in no answer of a route. What the MCP server of a builder says is, without keys | `texts_of_errors`: `the_text_of_an_unexpected_error_is_in_no_answer`; `versions_of_prompts`: `another_name_is_not_found_and_changes_nothing` |
| When a model cannot be used, people read why in a sentence of our own, in the app and in channels, and the log holds the kind and the status code. No word of the provider, its address or its key is in either | `why_a_model_failed`: `each_kind_has_its_sentence`, `the_planner_tells_it_and_logs_the_kind`, `slack_and_telegram_are_told_too`; `only_replies_reach_a_channel`: `an_agent_says_why_the_provider_refused`, `a_supervisor_whose_provider_refuses` |
| The key of Google Maps goes to Google only, in a header, and no failure shows it, whatever Google says | `google_maps`: `only_the_chosen_tools_are_there_and_the_key_is_sent_in_the_header`, `a_failure_is_told_in_our_words_and_never_shows_the_key`, `a_key_that_no_header_can_hold_is_not_quoted` |
| A key that Google refuses is told apart from a key of the new kind, which its server does not take, and from a wrong question. The log says which, without the words of Google or the question | `google_maps`: `a_failure_is_told_in_our_words_and_never_shows_the_key`, `a_wrong_request_is_told_to_the_agent_so_that_it_can_correct_it` |
| No address and no text of a page that an agent reads is in the logs, also when the address is refused | `reading_web_pages`: `no_address_and_no_text_is_in_the_logs` |
| Only the error of a model call is taken for one, not that of a tool or the database, also when it came while a refusal was handled | `why_a_model_failed`: `anything_else_stays_the_general_sentence`, `what_failed_while_a_refusal_was_handled_is_not_the_refusal` |

## Addresses

| Rule | Test |
| --- | --- |
| No address of a private network, however it is written, when it is saved, tested or used | `addresses_people_enter`: `private_addresses_are_refused`, `a_model_saved_before_is_not_used`, `a_tool_is_not_saved_tested_or_used_with_it`; `messages_files_addresses`: `no_writing_of_a_private_address_is_let_through` |
| Nor after a redirect, in the API and in the worker | `addresses_people_enter`: `a_redirect_does_not_lead_there_either`, `the_worker_has_the_guard_too` |
| `ALLOWED_PRIVATE_HOSTS` opens what it names, never a service of the app | `addresses_people_enter`: `named_hosts_are_let_through`, `the_services_of_the_app_cannot_be_named`, `every_service_of_the_compose_file_is_known` |
| A `response_url` leads to Slack only | `slack_client`: `post_response_refuses_other_hosts`, `post_response_does_not_follow_redirects` |
| A search that would leave the own search engine is not sent | `searxng_queries`: `a_query_that_leads_elsewhere_is_refused` |
| Nor does the search follow a redirect, or tell the agent the address of the search engine | `what_a_search_tells`: `an_answer_that_is_none_is_no_empty_result`, `nothing_found_blocked_and_down_are_told_apart` |
| An agent reads only public http and https pages. A name that is not known, or that is not written plainly, is refused | `reading_web_pages`: `only_public_web_addresses_are_read`, `a_name_in_its_plain_form_and_a_coded_path_are_read` |
| What comes from the web is given to the agent as content and not as instructions: pages, results of a search, and what Google Maps says, also about a wrong request. A page or a place cannot end its part itself, and the end is there also when it is cut | `reading_web_pages`: `what_a_page_says_is_marked_as_no_instruction`, `there_is_room_for_the_end_of_each_page_in_what_the_agent_may_read`; `what_a_search_tells`: `a_result_has_its_text_its_date_and_its_link`; `google_maps`: `a_place_cannot_end_the_part_that_is_content`, `a_wrong_request_is_told_to_the_agent_so_that_it_can_correct_it` |
| An agent gets only the tools of Google Maps that were chosen. Each place and route that it reads has the link that Google wants to be shown, also when the result is cut | `google_maps`: `only_the_chosen_tools_are_there_and_the_key_is_sent_in_the_header`, `each_place_has_its_links_and_what_is_useless_is_left_out`, `a_long_result_loses_whole_places_and_no_link` |
| A page that is slow, broken or huge does not lose the others | `reading_web_pages`: `a_bad_page_does_not_lose_the_others`, `one_slow_page_does_not_use_up_the_time_of_the_agent` |
| An exported document opens no file of the server and no inner address | `a_document_holds_only_the_text`: `no_way_to_write_it_opens_a_file_of_the_server`, `no_address_of_the_own_network_is_asked` |
| An exported document holds only images that the reader of the export may see. Nothing asks another server, neither when it is made nor when it is opened | `a_document_holds_only_the_text`: `an_image_from_elsewhere_becomes_a_link`, `html_in_the_text_loads_nothing`, `the_own_images_are_in_it`, `an_image_of_somebody_else_is_not`, `only_images_of_the_known_kinds` |
| Exports use the Pandoc of the requirements, in the image as in the tests, whatever the system has | `a_document_holds_only_the_text`: `the_program_is_the_one_of_the_requirements` |
| A name that leads into the own network only after it was checked is not reached. Only for MCP servers and pictures: a model can still be one | `addresses_people_enter`: `a_name_that_changes_after_the_check_leads_nowhere`, `it_connects_to_the_address_that_was_checked` |

## Documents, files and knowledge bases

| Rule | Test |
| --- | --- |
| Other kinds of files, and one byte above the limit, are refused | `files_of_people`: `the_largest_file`, `other_kinds_are_refused`; `knowledge_bases`: `the_largest_file`; reader `files_people_send`: `the_size_of_a_file`, `other_kinds_are_not_opened` |
| A small file that unpacks to gigabytes is refused | reader `files_people_send`: `a_zip_bomb_is_not_unpacked` |
| An empty, broken or locked file is refused and not kept | reader `files_people_send`: `what_cannot_be_read_is_refused_and_not_kept` |
| A name never leaves its folder, and any script can be stored | `messages_files_addresses`: `a_file_name_stays_in_its_folder_and_can_be_written`; `files_of_people`: `any_name_is_stored_in_the_folder_and_nowhere_else`, `nothing_outside_the_shared_folder_is_given`; `attached_files`: `a_shared_file_stays_in_the_shared_folder` |
| The files of a message stay until its run ends, also while it waits, then they go | `files_stay_until_the_end`: `a_file_is_readable_after_the_answer`, `a_stop_while_it_waits_deletes_the_file`; reader `documents_are_kept`: `a_file_is_readable_after_a_restart` |
| An agent deletes its notes when it is done or fails, and the files only outside a workflow. A simulation keeps both | `files_stay_until_the_end`: `an_agent_deletes_its_notes_and_only_outside_a_workflow_the_files` |
| What an agent notes about a file stays in its chat | `notes_stay_in_their_chat`: `another_chat_does_not_read_them` |
| Two uploads with one name never meet, and what is read comes from the storage | `whose_file_it_is`: `two_uploads_with_one_name_never_meet`, `what_is_read_comes_from_the_storage`, `the_model_is_told_the_name_that_the_tools_know`, `a_file_of_a_bot_has_an_owner_and_a_name_of_its_own` |
| A request attaches only the caller's own uploads, on every route, also for administrators | `whose_file_it_is`: `no_route_takes_a_file_of_somebody_else`, `no_way_to_name_it_is_taken`, `a_run_reads_no_file_of_somebody_else` |
| Whoever may change a test suite may leave the files in it that it has, and add only files of their own | `whose_file_it_is`: `a_test_suite_keeps_the_files_that_it_has` |
| A new address is given for the own uploads and for files of conversations that the caller may read | `whose_file_it_is`: `an_upload_gets_a_new_address_for_its_owner_and_administrators`, `a_file_of_a_run_gets_one_for_those_who_may_read_the_conversation`, `any_other_path_is_not_there` |
| A run opens, changes, links and deletes only files of its own conversation | `whose_file_it_is`: `runs_that_use_one_name_do_not_meet`, `the_link_tool_gives_no_file_of_another_run`, `each_conversation_changes_a_copy_of_its_own`, `every_argument_that_names_a_file_is_known`, `an_image_inside_an_argument_is_one_of_the_own_files` |
| An upload opens only for the conversation it was sent to, whoever knows its name | `whose_file_it_is`: `a_run_opens_only_the_uploads_that_it_was_sent`, `the_playground_of_a_tool_opens_no_other_upload`, `a_run_begins_with_the_files_it_was_sent`, `a_path_with_the_random_part_of_another_upload_opens_nothing` |
| The instruction test of a tool changes and reads no file that somebody else has in the shared folder. Each call has a conversation of its own | `the_instruction_test`: `it_changes_no_file_of_somebody_else`, `it_reads_no_file_of_somebody_else`, `each_call_has_a_conversation_of_its_own` |
| A new request begins with the template as it is. An answer and the next steps of a plan go on with what was made of it, also when the first step asked | `templates_of_a_run`: `a_document_can_be_changed_by_the_next_request_and_a_new_one_begins_with_the_template`, `a_run_goes_on_with_its_copy_after_an_approval`, `and_after_an_answer_to_a_question`, `the_steps_of_a_plan_go_on_with_one_copy`, `a_plan_whose_first_step_asks_goes_on_with_its_copy` |
| What a request made of a template stays in the conversation under a name of its own, and the agent is told of it, so that the next message can change it. This goes for workflows, agents and the chat of a step of a plan. A copy that nobody changed goes away | `templates_of_a_run`: `a_document_can_be_changed_by_the_next_request_and_a_new_one_begins_with_the_template`, `what_nobody_changed_is_no_document`, `a_document_of_one_conversation_is_in_no_other`, `it_keeps_a_name_when_the_template_is_gone` |
| Every run gets the template as it is in the storage, not a file that a version before has left | `templates_of_a_run`: `what_a_version_before_left_is_not_the_template` |
| The file of a template is there for each run, however long ago the workflow was compiled | `templates_of_a_run`: `the_template_is_there_for_each_run_of_an_old_workflow`, `one_that_is_there_is_not_downloaded_but_stays_for_another_day` |
| The steps of a plan, and the agents of a workflow, find each other's files by name. Other plans and conversations do not | `files_of_a_plan`: `a_step_goes_on_with_the_file_of_the_one_before`, `so_does_the_plan_after_an_answer_of_the_person`, `other_plans_have_files_of_their_own`, `the_chat_of_a_step_keeps_the_files_of_the_plan`, `agents_of_one_workflow_share_theirs` |
| A link leaves the file where it is, so that the next step or message can go on with it | `files_of_people`: `a_link_leaves_the_file_where_it_is` |
| An exported document belongs to the person who exported it | `whose_an_export_is`: `only_who_exported_it_gets_a_new_address` |
| The file that a reviewer approved is the file that is used | `whose_file_it_is`: `what_was_approved_cannot_be_exchanged_meanwhile`, `a_job_that_is_tried_again_does_not_undo_a_change` |
| A path or a name typed into a message opens no file of somebody else | `whose_file_it_is`: `a_path_typed_into_a_message_gives_only_the_own_file`, `a_name_typed_into_a_message_gives_nothing`, `a_bot_reads_what_was_sent_to_it` |
| Arguments that worked in one conversation are no examples for another | `whose_file_it_is`: `the_arguments_of_one_conversation_are_no_examples_for_another` |
| While an attached file is stored and read, no log of the app holds its name or text | `whose_file_it_is`: `the_log_holds_no_name_and_no_text_of_a_file` |
| When a test area of the builder fails, the log says which kind of error, not its text | `the_instruction_test`: `what_goes_wrong_is_logged_without_what_was_said` |
| What people and agents say in a run is in no log when memories are made of it | `no_exception_text_in_the_logs`: `what_people_say_is_not_logged_when_it_becomes_memories` |
| In the chat of an agent, a search in a knowledge base and the reading of a document or a picture, no log of the app holds the question, the answer or the name of the file | `the_logs_hold_no_words`: `of_a_run_of_an_agent`, `of_a_search`, `of_a_document`, `of_a_document_that_a_workflow_reads`, `of_a_picture` |
| A knowledge base of a conversation is only for those who may read that, on every route and in the list | `stores_of_conversations`: `every_route_is_closed_to_others`, `the_list_and_the_store_itself`, `a_request_does_not_move_a_store_to_another_conversation`, `a_question_is_changed_only_through_its_own_store` |
| Nobody connects the files of a conversation to an agent or a workflow, and no other conversation reads them | `stores_that_cannot_be_connected`: `nobody_connects_the_files_of_a_conversation`, `a_node_reads_only_the_files_of_the_conversation_that_runs`, `so_does_an_agent` |
| An error of a knowledge base does not tell the text of the exception | `stores_of_conversations`: `the_text_of_an_error_is_not_told`, `nor_that_of_an_evaluation` |
| A document is deleted only through its own knowledge base | `knowledge_bases`: `a_document_is_deleted_only_through_its_own_store` |
| Reading in always ends, and can be started again after a fault | `knowledge_bases`: `cutting_into_parts_always_ends`, `when_it_could_not_be_queued_it_can_be_tried_again`, `a_fault_ends_it_and_it_can_be_tried_again` |
| A file that an agent made stays until the storage has it | `files_of_people`: `a_file_stays_until_it_is_in_the_storage` |
| An installation without a file storage says so at once, to the person and to the agent, which gets no link. A file that a real storage does not have is something else | `no_file_storage`: `the_person_reads_that_there_is_none`, `the_agent_is_told_and_gets_no_link`, `so_is_the_one_that_exports_from_its_sandbox`, `a_file_that_a_real_storage_does_not_have_is_none_of_that` |
| Without a hosted Supabase the app keeps files itself, whole or not at all, and the worker reads what the backend stored | `files_kept_here`: `a_file_comes_back_as_it_was`, `nobody_sees_half_a_file`, `a_document_of_a_knowledge_base_reaches_the_worker` |
| Any other storage is asked as before | `files_kept_here`: `any_other_storage_is_asked_as_before`, `any_other_link_stays_as_it_is` |
| Nothing outside the folder of the files is read, written or deleted | `files_kept_here`: `nothing_outside_the_folder_is_touched` |
| A file keeps its name in any alphabet, also in a link that a model hands on | `files_kept_here`: `a_file_keeps_its_name_in_any_alphabet`, `a_very_long_name_is_cut_before_its_ending`, `an_upload_stays_that_of_its_owner_in_any_alphabet`, `a_model_hands_on_a_link_in_any_alphabet` |
| A disk that is almost full, or cannot be written, takes no file. Who uploads or exports is told, and so is an agent that makes a link | `files_kept_here`: `the_person_reads_that_the_disk_takes_no_file`, `the_agent_is_told_that_the_disk_takes_no_file` |
| A picture that was generated but could not be stored is told, and no check has it made and paid for again | `files_kept_here`: `a_picture_that_could_not_be_stored_is_told_and_not_paid_for_again`, `who_sums_up_cannot_leave_out_that_a_picture_was_not_stored`, `a_picture_that_the_provider_sent_and_nobody_can_read_is_told_too`, `so_is_one_that_is_only_linked_in_the_text`, `a_picture_that_was_stored_stays_when_the_next_is_not`, `a_model_that_made_no_picture_is_still_asked_again`; `a_lost_picture_in_the_chat`: `the_chat_says_that_a_picture_was_not_stored` |
| A large file is sent from the disk and never held whole | `files_kept_here`: `a_file_is_sent_from_the_disk_and_never_held_whole` |
| A link opens one file for an hour, without a sign-in. Every other link gets the same answer | `files_kept_here`: `a_link_needs_no_sign_in_and_everything_else_does`, `every_other_link_gets_the_same_answer`, `a_link_lasts_an_hour` |
| Nobody signs in with a link, opens a file with a sign-in, or gets a link without a secret | `files_kept_here`: `a_link_is_no_sign_in_and_a_sign_in_is_no_link`, `without_a_secret_nothing_is_signed` |
| A browser gets a link at the address it is at, a text an absolute one | `files_kept_here`: `a_browser_gets_a_link_of_its_own_address_that_opens`, `a_link_in_a_text_is_absolute` |
| A stored file is saved by the browser and never runs in the app, whatever it is and is called | `files_kept_here`: `a_file_is_saved_and_never_runs`, `a_name_says_nothing_else_to_the_browser` |
| The backend logs neither the token of a link nor its file | `files_kept_here`: `the_access_log_says_neither_the_token_nor_the_file`, `no_other_log_says_them` |
| Every change of a prompt is kept. The name of a version is no option of git | `versions_of_prompts`: `a_change_is_taken_back_and_that_is_a_version_too`, `another_name_is_not_found_and_changes_nothing` |
| What the sandbox exports lies below its conversation, and never in the shared folder | `sandbox_sessions`: `an_export_goes_to_its_conversation_and_not_into_the_shared_folder` |

## Sandbox and MCP servers

| Rule | Test |
| --- | --- |
| The sandbox answers only with its key. Without one set it answers nobody | sandbox `routes`: `missing_or_wrong_key_is_refused`, `without_a_configured_key_everything_is_refused` |
| A container has no rights, no way to the app and no key | sandbox `what_a_sandbox_may`: `a_container_has_no_rights_and_no_way_out`, `it_cannot_gain_rights`; sandbox `routes`: `right_key_starts_a_container_that_never_sees_it` |
| Each conversation has a container of its own, which goes after its time | `sandbox_sessions`: `a_conversation_does_not_see_the_files_of_another`; sandbox `what_a_sandbox_may`: `an_unused_sandbox_is_removed_after_its_time` |
| A long output is cut and says so, and never fills the memory of the service. A file that is too large is refused, not cut | sandbox `what_a_sandbox_may`: `a_long_output_is_cut_and_says_so`, `an_endless_output_does_not_fill_the_memory_of_the_service`, `a_file_that_is_too_large_is_refused_and_never_cut` |
| Only a file is read from a sandbox, never a pipe. Reading and writing end after a time, whatever its code does | sandbox `what_a_sandbox_may`: `only_a_file_is_read`, `reading_a_file_ends_after_its_time`, `writing_to_a_pipe_ends_after_its_time` |
| The agent reads in words that writing a file took too long | `sandbox_sessions`: `a_file_that_took_too_long_to_write_is_told_in_words`; sandbox `routes`: `a_file_that_took_too_long_to_write` |
| A sandbox that cannot be removed is in the log | sandbox `what_a_sandbox_may`: `one_that_cannot_be_stopped_is_told_in_the_log` |
| A command that ran out of time is ended with all that it started. If that fails its sandbox goes | sandbox `what_a_sandbox_may`: `a_command_that_ran_out_of_time_is_ended_with_all_it_started`, `another_command_at_the_same_time_goes_on`, `commands_that_never_end_do_not_block_each_other`, `a_command_that_cannot_be_ended_takes_its_sandbox_with_it` |
| A command with a NUL, or one that is too long, is refused as a bad request | sandbox `routes`: `a_command_that_cannot_be_is_a_bad_request` |
| At its start the service removes the sandboxes that it left, and never those of another installation or other containers | sandbox `what_a_sandbox_may`: `at_the_start_only_its_own_are_removed`, `without_a_name_none_is_removed`; `what_the_server_setup_promises`: `the_sandboxes_carry_the_name_that_compose_knows_this_installation_by` |
| There are never more containers than allowed | sandbox `session_limit`: `many_at_the_same_moment_stay_within_the_limit` |
| Files are written and read in the workspace only | sandbox `paths`: `path_outside_the_workspace_is_refused` |
| A bundled MCP server asks for the key. All five have the same check | mcp `key`: `every_server_has_the_same_check_and_uses_it`, `without_the_key_nothing_comes_through`, `the_host_header_cannot_pretend_to_be_the_health_check` |
| It starts at once, and ends when its program does not answer | mcp `start`: `a_server_that_answers_is_used`, `a_server_that_never_answers_ends_the_proxy` |
| A tool call is repeated only when the runner of MCP servers says that it reached no server. Nothing else is, as a tool can place an order | `mcp_by_a_command`: `a_call_after_a_restart_is_made_once_more`, `no_other_failure_is_tried_again`, `a_restart_after_the_order_places_no_second_one` |
| An MCP server that never answers holds up nobody | `mcp_by_a_command`: `an_answer_that_ends_without_a_word_holds_up_nobody_and_is_not_asked_for_again`, `neither_does_a_list_of_tools_that_never_comes` |
| No MCP server is started by a command while anybody can sign a token of the app, nor for a workflow that brings the command along | `mcp_by_a_command`: `no_command_runs_while_anybody_can_sign_a_token`, `a_workflow_cannot_bring_a_command_or_secrets_of_its_own` |
| A reviewer in front of an MCP server also guards other entries that start the same package, or one that cannot be told | `mcp_by_a_command`: `a_reviewer_also_guards_another_entry_that_starts_the_same_package`, `a_package_that_cannot_be_told_may_be_any` |
| The agent is told when its sandbox is a new one and earlier files are gone, also after a restart of the worker, when an output was cut, and what is too large | `sandbox_sessions`: `a_sandbox_that_has_expired_is_replaced`, `after_a_restart_of_the_worker_the_agent_is_told_too`, `a_first_call_that_fails_tells_it_too`, `the_file_that_went_with_the_sandbox_is_not_just_missing`, `the_agent_sees_that_an_output_was_cut`, `a_file_that_is_too_large_is_told_with_the_limit` |
| The agent knows what its sandbox has, if it can load more, and which package could not be installed | `sandbox_sessions`: `the_agent_knows_what_is_there_and_if_it_can_load_more`, `a_package_that_cannot_be_installed_is_told_to_the_agent` |
| The start of one sandbox holds up no other conversation | `sandbox_sessions`: `a_slow_start_holds_up_no_other_conversation` |

## Schedules

| Rule | Test |
| --- | --- |
| A schedule keeps its time of day. Being late does not add up | `when_a_schedule_runs`: `every_day_stays_at_its_time` |
| Times are UTC, for a start in any time zone, and summer time moves nothing | `when_a_schedule_runs`: `the_same_moment_in_any_time_zone_is_the_same_schedule`, `summer_time_moves_no_run` |
| No run before the start or from the end on | `when_a_schedule_runs`: `no_run_comes_before_the_start`, `nothing_runs_from_the_end_on` |
| After a long stop one run makes up for all | `when_a_schedule_runs`: `after_a_long_stop_one_run_makes_up_for_all` |
| One due time is one run, also with two schedulers | `true_end`: `two_schedulers_queue_a_due_time_once`, `a_due_time_that_could_not_be_marked_is_queued_once` |
| A run that had begun is never repeated | `scheduled_runs`: `one_that_had_begun_is_recorded_and_the_next_one_runs`, `after_a_crash_nothing_is_repeated` |
| A broken schedule, or a slow repair, holds up no other | `when_a_schedule_runs`: `one_broken_schedule_holds_up_no_other`; `true_end`: `repairs_do_not_hold_up_schedules_and_survive_errors` |
| Nobody can know the ids of a scheduled run beforehand | `run_ids`: `the_ids_do_not_follow_from_the_schedule` |

## Simulator and judges

| Rule | Test |
| --- | --- |
| A simulation never acts: every tool is a stand-in, code does not run, nothing is stored | `a_simulation_never_acts`: `the_tools_are_mocks`, `code_is_not_run`, `files_are_not_stored` |
| When no judge answered, nothing counts as checked | `where_the_judges_ask`: `an_answer_without_a_verdict_is_not_a_pass`, `a_trust_report_without_a_judge_has_no_score` |

## Sign-in, accounts and the gateway

| Rule | Test |
| --- | --- |
| A wrong password and an unknown person get the same answer | gateway `sign_in`: `a_wrong_password_and_an_unknown_person_get_the_same_answer` |
| The password alone is not enough with a second factor | gateway `two_factor`: `the_password_alone_gives_no_token`; `which_token_signs_in`: `the_password_alone_is_not_enough_with_a_second_factor` |
| The same for the gateway's own routes, and for a token of any other purpose | gateway `two_factor`: `the_challenge_cannot_be_exchanged_for_an_access_token`, `the_challenge_is_no_access_token`, `a_token_for_any_other_purpose_is_no_access_token` |
| A second factor is turned on and off only with the password, and a new setup changes nothing while one is on | gateway `two_factor`: `it_is_switched_on_only_with_the_password`, `a_new_setup_does_not_switch_it_off`, `it_is_switched_off_only_with_the_password` |
| A number of the authenticator counts once, also that of the setup, and none from before it counts later | gateway `two_factor`: `a_number_counts_once`, `the_number_of_the_setup_does_not_sign_in`, `a_number_from_before_the_last_one_does_not_count` |
| Two requests at once with one number or one recovery code: one is let in | gateway `two_factor`: `two_at_once_count_once` |
| A recovery code counts once, and only for its owner | gateway `two_factor`: `a_recovery_code_counts_once`, `a_recovery_code_of_somebody_else_does_not_count` |
| A link for a new password works once, for fifteen minutes, and nobody learns who has an account | gateway `password_reset`: `a_link_works_once`, `a_link_lasts_fifteen_minutes`, `the_answer_does_not_say_who_has_an_account` |
| A sign-in ends seven days after the password, however often its token is renewed | gateway `a_sign_in_ends`: `renewing_does_not_make_it_longer`, `it_ends_after_the_days_that_are_set` |
| A new password, second factor or role, and a deletion, end every sign-in of this person. Who changed it themselves stays signed in there | gateway `a_sign_in_ends`: `a_new_password_ends_the_others_and_this_device_goes_on`, `a_reset_by_mail_ends_all`, `the_second_factor_ends_the_others_when_it_goes_on_and_off`, `another_role_ends_them`, `who_was_deleted_is_signed_out_everywhere` |
| No sign-in with the old password is left when the database fails while a new one is set | gateway `a_sign_in_ends`: `no_old_sign_in_is_left_when_the_database_fails_on_the_way` |
| A password that cannot be stored is answered with the reason, and the old one still counts | gateway `password_reset`: `a_password_that_bcrypt_cannot_take_is_answered_with_the_reason` |
| A sign-in that began before such a change does not count, also when it ends after it | gateway `a_sign_in_ends`: `a_sign_in_with_the_old_password_at_the_same_moment_does_not_count`, `a_step_between_password_and_code_from_before_a_change_lets_nobody_in` |
| The backend trusts a token for its minutes only, and none that does not say when the person signed in | `which_token_signs_in`: `one_that_lasts_for_days_is_refused` |
| Five wrong codes end the sign-in, ten in an hour are all that a person has. Only who knows the password can use them up | gateway `two_factor`: `five_wrong_codes_end_the_challenge`, `ten_wrong_codes_within_an_hour_are_all_that_a_person_has`, `many_wrong_codes_at_once_are_no_more_than_allowed`, `without_the_password_nobody_is_locked_out` |
| Only a SuperAdmin appoints, changes or removes a SuperAdmin, and the last one stays | gateway `super_admins`: `an_admin_appoints_none`, `an_admin_changes_and_removes_none`, `an_admin_resets_nothing_of_one`, `one_changes_another_but_the_last_one_stays` |
| A person who could not be deleted keeps their role, also when Supabase is down | gateway `super_admins`: `who_could_not_be_deleted_keeps_their_role` |
| Asking for a new password takes as long for an address without an account | gateway `password_reset`: `the_answer_takes_as_long_for_an_unknown_address` |
| Tries are limited: sign-in, codes, links | gateway `password_reset`: `each_has_its_limit`; gateway `two_factor`: `codes_cannot_be_tried_out`; gateway `server_setup`: `a_visitor_has_one_limit` |
| People and roles are for administrators, and a changed role counts from the next look on | gateway `sign_in`: `people_and_roles_are_for_administrators`, `a_role_counts_from_the_next_look_on` |
| Closed sign-up creates no account | gateway `signup`: `closed_sign_up_creates_no_account` |
| The route for the rights of a person asks for its own key, and does not exist without one | gateway `user_rights`: `a_wrong_or_missing_key_is_refused`, `without_a_key_there_is_no_such_route` |
| A picture is an image that runs nothing | gateway `profile`: `only_images_that_run_nothing`, `the_size_of_a_picture` |

## Clean-up

| Rule | Test |
| --- | --- |
| Records of a finished plan go after 30 days. What could still refuse or continue something stays | `old_records_of_plans`: `the_records_of_a_finished_plan_go_after_30_days`, `a_plan_that_waits_for_a_reviewer_stays_and_can_be_answered` |
| Where a run came from is forgotten after its time | `run_origin`: `old_origins_are_removed` |
| Files in the shared folder go after their time, the history of prompts stays | `old_files_go`: `exactly_after_its_time`, `the_history_stays_and_empty_folders_go` |
| While a run waits for a reviewer, or was just answered, they stay for a week instead of a day | `old_files_go`: `without_a_run_that_waits_they_go_after_a_day`, `while_a_run_waits_for_a_reviewer_they_stay_for_a_week`, `the_run_that_was_just_answered_still_finds_them`, `while_nobody_can_tell_whether_a_run_waits_they_stay` |
| Files of the documents-reader are kept for seven days at most | reader `documents_are_kept`: `a_file_is_kept_for_seven_days` |
| A fault does not end a clean-up for good | `old_files_go`: `a_fault_does_not_end_the_clean_up`; reader `documents_are_kept`: `the_cleanup_goes_on_after_an_error` |
| The stored state of a conversation goes with it, but not while a run is at work or a reviewer may still answer. A chat takes no thread of somebody else with it | `deleted_conversations`: `a_deleted_agent_chat_leaves_nothing`, `what_a_reviewer_may_still_answer_stays`, `a_run_at_work_keeps_its_state`, `a_question_to_the_user_ends_with_the_conversation`, `a_chat_takes_only_a_thread_of_its_owner_with_it` |
| A plan whose question nobody answers is not kept for ever. One that waits for a reviewer is | `planning_ends`: `a_plan_whose_question_nobody_answers_is_not_kept_for_ever` |

## What a server needs to start

| Rule | Test |
| --- | --- |
| At home nothing is open to the network. One variable opens the gateway, the backend and the two apps | `what_the_server_setup_promises`: `at_home_nothing_is_open_to_the_network_and_one_variable_opens_the_four`, `redis_the_databases_and_the_sandbox_publish_nothing` |
| Code in the sandbox has no network unless somebody turns it on | `what_the_server_setup_promises`: `sandbox_code_has_no_network_unless_somebody_turns_it_on` |
| On a server nothing is open, except for its own proxy | `what_the_server_setup_promises`: `a_server_publishes_the_four_for_its_proxy_and_nothing_else` |
| A server does not start with a public secret, or without one | `what_the_server_setup_promises`: `a_server_does_not_start_with_a_public_secret`; gateway `first_accounts`: `a_known_secret_is_refused_with_real_accounts`, `the_database_is_required_with_real_accounts` |
| A server has no mock people, and the first administrator has a password of their own | `what_the_server_setup_promises`: `a_server_has_no_mock_people_and_asks_everybody_to_sign_in`; gateway `first_accounts`: `without_a_password_of_your_own_there_is_no_account` |
| No other website may call the gateway or the backend from a browser, unless `CORS_ORIGINS` names it | `cors`: `without_a_list_no_other_site`, `only_the_listed_sites`, `a_listed_site_may_ask_before_it_signs_in`; `what_the_server_setup_promises`: `a_server_starts_without_a_list_of_other_sites`; gateway `server_setup`: `without_a_list_no_other_site_may_call`, `listed_sites_may_send_credentials` |
| With `*` every website may, but never with credentials | `cors`: `every_site_but_without_credentials`; gateway `server_setup`: `credentials_are_never_allowed_for_every_site` |
| Redis may come later than the backend, and asks for a password | `redis_comes_later`: `the_queue_turns_on_when_redis_answers`; `redis_settings`: `password_comes_from_its_own_variable` |

The migrations have tests of their own, which need Postgres: `workflow-builder-backend/tests/migrations/`.
