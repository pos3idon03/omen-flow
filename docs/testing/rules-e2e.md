# Rules of the whole app, and the end-to-end tests that prove them

The tests are in `e2e/suite/`, see [e2e/README.md](../../e2e/README.md). They run against the real Compose stack. What an
agent does outside is counted by a stand-in, so "nothing happens" means that no call arrived there.

## Sign-in and roles

| Rule | Test |
| --- | --- |
| Sign in, be refused with a wrong password, sign out, in both apps | `test_sign_in`: `a_person_signs_in_and_out` |
| A sign-in ends a week after the password, and then leads to the sign-in page | `test_sign_in`: `a_sign_in_ends_a_week_after_the_password` |
| Who comes back within the week is still signed in, with a token of 15 minutes that wins no time | `test_sign_in`: `who_comes_back_within_the_week_is_still_signed_in_and_wins_no_time` |
| The backend takes no token after its minutes | `test_sign_in`: `the_backend_takes_no_token_after_its_minutes` |
| Without a sign-in the API gives nothing | `test_sign_in`: `who_is_not_signed_in_gets_nothing_from_the_api` |
| A Viewer starts only the workflows of their roles, and sees only these in the chat | `test_roles`: `a_viewer_starts_only_the_workflows_he_was_given`, `the_chat_offers_a_viewer_only_his_workflows` |
| A Viewer builds nothing, over the API and on screen | `test_roles`: `a_viewer_builds_nothing`, `the_builder_app_shows_a_viewer_no_button_to_build` |
| Only an Admin names reviewers; without a role there is nothing | `test_roles`: `only_an_admin_names_reviewers`, `without_a_role_there_is_nothing` |
| A Viewer changes nothing that counts for everybody | `test_roles`: `a_viewer_changes_nothing_that_counts_for_everybody` |

## Approvals

| Rule | Test |
| --- | --- |
| A guarded tool runs only after the approval, and once, also with a double click | `test_approvals`: `approved_on_screen_it_runs_once_also_with_a_double_click` |
| Two tabs, or many answers at the same moment: it runs once | `test_approvals`: `approved_in_two_tabs_it_runs_once`, `many_answers_at_the_same_moment_let_it_run_once` |
| A rejected tool does not run | `test_approvals`: `rejected_on_screen_it_does_not_run` |
| Who is no reviewer cannot answer, also not the person who asked | `test_approvals`: `who_is_no_reviewer_cannot_answer` |
| A typed "yes" is no approval | `test_approvals`: `a_typed_yes_is_no_approval` |
| An answer belongs to its question, not to the next one | `test_approvals`: `the_answer_to_an_old_question_does_not_answer_the_next` |
| A long action can be read to its end and decided on a phone | `test_screens`: `a_long_action_can_be_read_and_decided_on_a_phone` |

## Workflows, runs and plans

| Rule | Test |
| --- | --- |
| A workflow that was built on screen is saved, executed and answers | `test_builder`: `a_workflow_made_on_screen_answers` |
| The chat starts the workflow that fits, or says what there is | `test_runs`: `the_app_chooses_the_workflow_that_fits`, `without_a_fitting_workflow_it_says_what_there_is` |
| A person chooses the workflow and goes on in the same conversation | `test_runs`: `a_person_chooses_the_workflow_and_goes_on_in_the_same_conversation` |
| A reload shows the work, the question and the end | `test_runs`: `a_reload_shows_the_work_the_question_and_the_end` |
| After Stop no tool runs, and a later approval does nothing | `test_runs`: `stopped_while_the_model_thinks_no_tool_runs`, `stopped_while_it_waits_a_later_approval_does_nothing` |
| A question outlives a restart of the worker | `test_runs`: `a_question_outlives_a_restart_of_the_worker` |
| A restart during the work is told, and nothing is done twice | `test_runs`: `a_restart_during_the_work_is_told_and_repeats_nothing` |
| An error of the model is told, a busy model is asked again | `test_runs`: `an_error_of_the_model_is_told`, `a_busy_model_is_asked_again` |
| A plan runs each step once, also through reload and reopening from Threads | `test_plans`: `a_plan_runs_each_step_once_also_when_the_page_is_left` |
| An agent with a plan shows its steps while it works, and its report is there once, also after a reload | `test_live_status`: `the_chat_shows_the_plan_and_the_report_once`, `the_test_chat_of_the_builder_does_so_too` |
| A plan that is stopped while it waits does not do the guarded step | `test_plans`: `a_plan_that_is_stopped_while_it_waits_pays_nothing` |
| A schedule that is due runs once, one for later does not run | `test_schedules`: `a_schedule_that_is_due_runs_once_and_one_for_later_does_not` |
| The simulator does nothing real | `test_schedules`: `the_simulator_sends_no_real_money` |

## Documents and tools

| Rule | Test |
| --- | --- |
| The text of PDF, Word and Excel files reaches the agent, also after an approval; a removed file does not | `test_documents`: `the_agent_gets_the_text_of_the_files_also_after_an_approval` |
| A kind of file that cannot be read is refused at once | `test_documents`: `a_kind_of_file_that_the_app_cannot_read_is_refused_at_once` |
| An agent makes Word, Excel, PowerPoint and PDF files and reads them again | `test_documents`: `an_agent_makes_office_files_and_reads_them_again` |
| An answer is exported as a Word, PowerPoint, PDF and HTML file that opens | `test_documents`: `an_answer_is_exported_in_each_format` |
| A document of a knowledge base is stored by the backend and read in by the worker | `test_documents`: `a_document_of_a_knowledge_base_is_read_in` |
| A web search gives the agent what was found | `test_tools`: `the_agent_searches_the_web_and_gets_what_is_found` |
| Each conversation has a sandbox of its own | `test_tools`: `the_sandbox_runs_code_and_keeps_its_files_for_itself` |
| One more conversation than there are sandboxes still gets one | `test_tools`: `one_more_conversation_than_there_are_sandboxes_still_gets_one` |
| Code in the sandbox does not reach the services of the app | `test_tools`: `code_in_the_sandbox_does_not_reach_the_app` |
| The sandbox has no network, and the libraries for tables, pictures and documents | `test_tools`: `the_sandbox_has_no_network_and_draws_a_picture` |
| The sandbox refuses a call without its key | `test_tools`: `the_sandbox_refuses_who_does_not_have_its_key` |
| A server that somebody adds is tested and used, and its key is never shown | `test_tools`: `a_server_added_on_screen_is_tested_and_used_and_its_key_stays_secret`, `a_wrong_key_is_told_and_not_shown` |
| An address inside the network of the app is refused | `test_tools`: `an_address_inside_the_network_is_refused` |

## Telegram and Slack

| Rule | Test |
| --- | --- |
| Connect a bot on screen with the code, start a workflow and get the result in the same conversation | `test_channels`: `a_person_connects_a_bot_on_screen_and_works_from_telegram`, `a_bot_in_slack_belongs_to_who_sent_the_code` |
| Only the owner gets an answer; a code works once | `test_channels`: `only_the_owner_gets_an_answer_from_a_bot`, `a_pairing_code_works_once` |
| Who lost their role starts nothing from their bot | `test_channels`: `who_lost_their_role_starts_nothing_from_their_bot` |
| A forged or old signature, or a wrong header, is refused | `test_channels`: `a_forged_telegram_message_is_refused`, `a_forged_or_repeated_slack_event_starts_nothing_more` |
| The same message twice is one run | `test_channels`: `a_telegram_message_that_comes_twice_counts_once`, `a_forged_or_repeated_slack_event_starts_nothing_more` |
| A button in Slack approves once or rejects; a typed "yes" and a forged click do not | `test_channels`: `a_button_in_slack_approves_once`, `a_button_in_slack_rejects` |
| A token that does not work is not kept | `test_channels`: `a_token_that_slack_or_telegram_refuses_is_not_kept` |

## Privacy

What belongs to another is "not found", so that nobody learns that it exists.

| Rule | Test |
| --- | --- |
| Runs, threads and approvals of another | `test_privacy`: `the_run_and_the_conversation_of_another_are_not_found` |
| Conversations of another, also on screen | `test_privacy`: `the_list_of_conversations_is_ones_own` |
| Plans of another | `test_privacy`: `a_plan_of_another_is_not_found` |
| The bot of another, also for an Admin | `test_privacy`: `the_bot_of_another_is_not_found` |

## Screens

| Rule | Test |
| --- | --- |
| Every page of the builder at 1024, 1280 and 1920: no error in the console, no scrolling sideways, its main control can be used | `test_screens`: `a_page_of_the_builder` |
| Every page of the chat, the same at 360, 390, 768, 844x390 and 1280 | `test_screens`: `a_page_of_the_chat` |
| The pages before the sign-in, the same in both apps | `test_screens`: `a_page_before_the_sign_in` |
| The office is drawn, and stays so when its data is loaded again | `test_screens`: `the_office_stays_drawn_when_it_is_loaded_again` |

## Installing and updating

| Rule | Test |
| --- | --- |
| A new database has every migration | `test_deployment`: `a_new_database_has_every_migration` |
| A volume from before migration 078 is updated and keeps its data; the next start changes nothing | `test_deployment`: `the_database_of_an_older_version_is_updated_and_keeps_its_data` |
| Redis refuses a missing or a wrong password | `test_deployment`: `redis_answers_nobody_without_the_password` |

## Known faults that the tests allow for

- **The live states in the office** (`/api/office/status/stream`) are refused with 401, because the page cannot send its
  sign-in with an `EventSource`. `test_screens` allows this one error in the console.
- **The list of users on the roles page** (`/admin/users-with-roles`) is answered with 501 when the sign-in is the local
  one, which has no such list. That is how it is meant, and `test_screens` allows it too.
