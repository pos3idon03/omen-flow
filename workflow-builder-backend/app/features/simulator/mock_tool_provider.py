"""Mock Tool Provider: returns deterministic responses for external tools during dry-run execution.

When execution_mode is 'dry_run', tools are replaced with mock versions
that return plausible response shapes so the agent can continue its
execution trajectory without hitting real APIs.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from langchain_core.tools import BaseTool, ToolException
from pydantic import Field

from app.utils.logger import get_logger

logger = get_logger(__name__)


MOCK_RESPONSES: dict[str, dict[str, Any]] = {
    # ── Gmail ────────────────────────────────────────────────────────────
    "nango_gmail_toolkit": {
        "send_message": {"thread_id": "mock_thread_{uid}", "message_id": "mock_msg_{uid}", "status": "sent"},
        "search_messages": {"messages": [{"id": "mock_msg_1", "subject": "Mock Subject", "from": "user@example.com", "snippet": "Mock email content"}]},
        "get_message": {"id": "mock_msg_1", "subject": "Mock Subject", "body": "Mock email body content", "from": "user@example.com"},
        "list_messages": {"messages": [{"id": "mock_msg_1", "subject": "Mock Subject", "snippet": "Mock email content"}]},
        "list_labels": {"labels": [{"id": "INBOX", "name": "INBOX"}, {"id": "SENT", "name": "SENT"}]},
        "create_draft": {"draft_id": "mock_draft_{uid}", "message_id": "mock_msg_{uid}", "status": "draft"},
        "reply_message": {"thread_id": "mock_thread_{uid}", "message_id": "mock_reply_{uid}", "status": "sent"},
        "modify_labels": {"status": "success", "labels_added": [], "labels_removed": []},
        "trash_message": {"status": "success", "message_id": "mock_msg_1"},
        "get_thread": {"thread_id": "mock_thread_1", "messages": [{"id": "mock_msg_1", "subject": "Mock Subject"}]},
        "gmail_me": {"email": "user@example.com", "messages_total": 1024, "threads_total": 512},
        "default": {"status": "success", "message": "Mock Gmail operation completed"},
    },
    # ── Slack ────────────────────────────────────────────────────────────
    "nango_slack_toolkit": {
        "send_message": {"ok": True, "channel": "C0000000001", "ts": "1700000000.000001"},
        "search_messages": {"messages": [{"text": "Mock slack message", "channel": "C0000000001", "ts": "1700000000.000001"}]},
        "list_channels": {"channels": [{"id": "C0000000001", "name": "general"}, {"id": "C0000000002", "name": "random"}]},
        "get_history": {"messages": [{"text": "Mock message", "ts": "1700000000.000001", "user": "U0000000001"}]},
        "get_thread": {"messages": [{"text": "Thread reply", "ts": "1700000000.000002", "user": "U0000000001"}]},
        "list_users": {"members": [{"id": "U0000000001", "name": "mockuser", "real_name": "Mock User"}]},
        "get_user": {"id": "U0000000001", "name": "mockuser", "real_name": "Mock User", "email": "mockuser@example.com"},
        "update_message": {"ok": True, "channel": "C0000000001", "ts": "1700000000.000001"},
        "default": {"ok": True, "status": "success"},
    },
    # ── Google Calendar ──────────────────────────────────────────────────
    "nango_google_calendar_toolkit": {
        "create_event": {"event_id": "mock_event_{uid}", "status": "confirmed", "html_link": "https://calendar.google.com/mock"},
        "list_events": {"events": [{"id": "mock_event_1", "summary": "Mock Event", "start": "2026-01-01T10:00:00Z"}]},
        "get_event": {"id": "mock_event_1", "summary": "Mock Event", "start": "2026-01-01T10:00:00Z", "end": "2026-01-01T11:00:00Z"},
        "update_event": {"event_id": "mock_event_1", "status": "confirmed"},
        "delete_event": {"status": "success"},
        "search_events": {"events": [{"id": "mock_event_1", "summary": "Mock Event"}]},
        "list_calendars": {"calendars": [{"id": "primary", "summary": "My Calendar", "timeZone": "Europe/Athens"}]},
        "get_timezone": {"calendar_id": "primary", "timeZone": "Europe/Athens", "summary": "My Calendar"},
        "get_current_datetime": {"utc": "2026-01-01T12:00:00+00:00", "date": "2026-01-01", "time": "12:00:00", "timezone": "UTC", "calendar_timezone": "Europe/Athens"},
        "default": {"status": "success"},
    },
    # ── Google Drive ─────────────────────────────────────────────────────
    "nango_google_drive_toolkit": {
        "search_files": {"files": [{"id": "mock_file_1", "name": "document.pdf", "mime_type": "application/pdf"}]},
        "read_file": {"content": "Mock file content from document.pdf", "name": "document.pdf"},
        "list_folder": {"files": [{"id": "mock_file_1", "name": "document.pdf"}, {"id": "mock_file_2", "name": "report.docx"}]},
        "create_file": {"file_id": "mock_file_{uid}", "name": "uploaded_file.pdf", "web_view_link": "https://drive.google.com/mock"},
        "update_file_metadata": {"file_id": "mock_file_1", "status": "updated"},
        "delete_file": {"status": "success"},
        "default": {"status": "success", "file_id": "mock_file_{uid}"},
    },
    # ── Google Sheets ─────────────────────────────────────────────────────
    "nango_google_sheets_toolkit": {
        "get_spreadsheet_info": {"spreadsheetId": "mock_ss_1", "title": "Mock Sheet", "sheets": [{"sheetId": 0, "title": "Sheet1"}]},
        "read_cells": {"range": "Sheet1!A1:D5", "values": [["Header1", "Header2"], ["val1", "val2"]]},
        "write_cells": {"updatedRange": "Sheet1!A1:B2", "updatedRows": 2, "updatedColumns": 2},
        "create_spreadsheet": {"spreadsheetId": "mock_ss_{uid}", "spreadsheetUrl": "https://docs.google.com/spreadsheets/mock"},
        "default": {"status": "success"},
    },
    # ── Google Docs ───────────────────────────────────────────────────────
    "nango_google_docs_toolkit": {
        "get_document": {"documentId": "mock_doc_1", "title": "Mock Document", "text": "Hello World"},
        "create_document": {"documentId": "mock_doc_{uid}", "title": "New Document"},
        "insert_text": {"inserted": True, "characters": 11},
        "replace_all_text": {"replacedCount": 3},
        "default": {"status": "success"},
    },
    # ── Google Slides ─────────────────────────────────────────────────────
    "nango_google_slides_toolkit": {
        "get_presentation": {"presentationId": "mock_pres_1", "title": "Mock Presentation", "slideCount": 2},
        "create_presentation": {"presentationId": "mock_pres_{uid}", "title": "New Presentation"},
        "create_slide": {"slideObjectId": "mock_slide_{uid}", "layout": "BLANK"},
        "replace_all_text": {"replacedCount": 5},
        "default": {"status": "success"},
    },
    # ── Outlook ──────────────────────────────────────────────────────────
    "nango_outlook_toolkit": {
        "send_message": {"message_id": "mock_outlook_msg_{uid}", "status": "sent"},
        "list_messages": {"messages": [{"id": "mock_msg_1", "subject": "Mock Subject", "from": "user@example.com"}]},
        "get_message": {"id": "mock_msg_1", "subject": "Mock Subject", "body": "Mock email body"},
        "create_draft": {"draft_id": "mock_draft_{uid}", "status": "draft"},
        "reply_message": {"message_id": "mock_reply_{uid}", "status": "sent"},
        "search_messages": {"messages": [{"id": "mock_msg_1", "subject": "Mock Subject"}]},
        "list_mail_folders": {"folders": [{"id": "inbox", "name": "Inbox"}, {"id": "sent", "name": "Sent Items"}]},
        "list_events": {"events": [{"id": "mock_event_1", "subject": "Mock Meeting"}]},
        "get_event": {"id": "mock_event_1", "subject": "Mock Meeting", "start": "2026-01-01T10:00:00Z"},
        "create_event": {"event_id": "mock_event_{uid}", "status": "confirmed"},
        "update_event": {"event_id": "mock_event_1", "status": "updated"},
        "delete_event": {"status": "success"},
        "default": {"status": "success"},
    },
    # ── GitHub ───────────────────────────────────────────────────────────
    "nango_github_toolkit": {
        "create_issue": {"number": 42, "url": "https://github.com/mock/repo/issues/42", "title": "Mock Issue"},
        "list_repos": {"repositories": [{"full_name": "mock/repo", "description": "Mock repository"}]},
        "get_repo": {"full_name": "mock/repo", "description": "Mock repository", "default_branch": "main"},
        "search_code": {"items": [{"path": "src/main.py", "repository": "mock/repo"}]},
        "list_issues": {"issues": [{"number": 42, "title": "Mock Issue", "state": "open"}]},
        "get_issue": {"number": 42, "title": "Mock Issue", "state": "open", "body": "Mock issue body"},
        "list_prs": {"pull_requests": [{"number": 7, "title": "Mock PR", "state": "open"}]},
        "get_pr": {"number": 7, "title": "Mock PR", "state": "open", "mergeable": True},
        "create_comment": {"id": 101, "body": "Mock comment created"},
        "get_file_contents": {"name": "README.md", "content": "# Mock Repo", "encoding": "utf-8"},
        "list_branches": {"branches": [{"name": "main"}, {"name": "develop"}]},
        "default": {"status": "success"},
    },
    # ── LinkedIn ─────────────────────────────────────────────────────────
    "nango_linkedin_toolkit": {
        "create_text_post": {"post_id": "mock_post_{uid}", "status": "published"},
        "create_article_post": {"post_id": "mock_post_{uid}", "status": "published"},
        "create_image_post": {"post_id": "mock_post_{uid}", "status": "published"},
        "get_profile": {"id": "mock_profile_1", "name": "Mock User", "headline": "Software Engineer"},
        "delete_post": {"status": "success"},
        "default": {"status": "success"},
    },
    # ── LinkedIn Org ─────────────────────────────────────────────────────
    "nango_linkedin_org_toolkit": {
        "create_text_post": {"post_id": "mock_org_post_{uid}", "status": "published"},
        "create_image_post": {"post_id": "mock_org_post_{uid}", "status": "published"},
        "list_organizations": {"organizations": [{"id": "mock_org_1", "name": "Mock Org"}]},
        "read_posts": {"posts": [{"id": "mock_post_1", "text": "Mock org post"}]},
        "edit_post": {"post_id": "mock_post_1", "status": "updated"},
        "delete_post": {"status": "success"},
        "read_comments": {"comments": [{"id": "mock_comment_1", "text": "Mock comment"}]},
        "reply_to_comment": {"comment_id": "mock_reply_{uid}", "status": "created"},
        "default": {"status": "success"},
    },
    # ── Asana (MCP-discovered tools; names may vary) ────────────────────
    "nango_asana_toolkit": {
        "create_task": {"task_id": "mock_task_{uid}", "name": "Mock Task", "status": "open"},
        "default": {"status": "success"},
    },
    # ── Jira ─────────────────────────────────────────────────────────────
    "nango_jira_toolkit": {
        "create_issue": {"key": "MOCK-123", "id": "mock_jira_{uid}", "self": "https://jira.mock.com/issue/MOCK-123"},
        "search_issues": {"issues": [{"key": "MOCK-1", "summary": "Mock Issue", "status": "To Do"}]},
        "list_projects": {"projects": [{"key": "MOCK", "name": "Mock Project"}]},
        "get_project": {"key": "MOCK", "name": "Mock Project", "lead": "mockuser"},
        "get_issue": {"key": "MOCK-123", "summary": "Mock Issue", "status": "To Do"},
        "update_issue": {"key": "MOCK-123", "status": "updated"},
        "add_comment": {"id": "mock_comment_{uid}", "body": "Mock comment"},
        "list_transitions": {"transitions": [{"id": "1", "name": "To Do"}, {"id": "2", "name": "In Progress"}]},
        "transition_issue": {"status": "success"},
        "default": {"status": "success"},
    },
    # ── Notion ───────────────────────────────────────────────────────────
    "nango_notion_toolkit": {
        "create_page": {"page_id": "mock_page_{uid}", "url": "https://notion.so/mock"},
        "search": {"results": [{"id": "mock_page_1", "title": "Mock Page"}]},
        "retrieve_page": {"id": "mock_page_1", "title": "Mock Page", "url": "https://notion.so/mock"},
        "update_page": {"id": "mock_page_1", "status": "updated"},
        "archive_page": {"id": "mock_page_1", "archived": True},
        "query_database": {"results": [{"id": "mock_row_1", "properties": {}}]},
        "create_database_row": {"id": "mock_row_{uid}", "status": "created"},
        "retrieve_database": {"id": "mock_db_1", "title": "Mock Database"},
        "retrieve_block_children": {"results": [{"id": "mock_block_1", "type": "paragraph"}]},
        "append_block_children": {"status": "success"},
        "list_users": {"results": [{"id": "mock_user_1", "name": "Mock User"}]},
        "default": {"status": "success"},
    },
    # ── Salesforce ───────────────────────────────────────────────────────
    "nango_salesforce_toolkit": {
        "query": {"records": [{"Id": "mock_sf_1", "Name": "Mock Record"}], "totalSize": 1},
        "describe": {"name": "Account", "fields": [{"name": "Id"}, {"name": "Name"}]},
        "list_objects": {"sobjects": [{"name": "Account"}, {"name": "Contact"}]},
        "get_record": {"Id": "mock_sf_1", "Name": "Mock Record"},
        "salesforce_create": {"id": "mock_sf_{uid}", "success": True},
        "salesforce_update": {"id": "mock_sf_1", "success": True},
        "salesforce_delete": {"id": "mock_sf_1", "success": True},
        "default": {"success": True, "status": "success"},
    },
    # ── Telegram ─────────────────────────────────────────────────────────
    "nango_telegram_toolkit": {
        "send_message": {"message_id": 12345, "chat_id": -100123456, "status": "sent"},
        "get_me": {"id": 123456789, "first_name": "MockBot", "username": "mockbot"},
        "get_chat": {"id": -100123456, "title": "Mock Chat", "type": "group"},
        "get_updates": {"updates": [{"update_id": 1, "message": {"text": "Hello"}}]},
        "edit_message": {"message_id": 12345, "status": "edited"},
        "delete_message": {"status": "success"},
        "forward_message": {"message_id": 12346, "status": "forwarded"},
        "send_photo": {"message_id": 12347, "status": "sent"},
        "default": {"ok": True},
    },
    # ── WhatsApp ─────────────────────────────────────────────────────────
    "nango_whatsapp_toolkit": {
        "send_text_message": {"message_id": "wamid.mock_{uid}", "status": "sent"},
        "send_template_message": {"message_id": "wamid.mock_{uid}", "status": "sent"},
        "send_media_message": {"message_id": "wamid.mock_{uid}", "status": "sent"},
        "send_interactive_message": {"message_id": "wamid.mock_{uid}", "status": "sent"},
        "mark_as_read": {"status": "success"},
        "get_business_profile": {"name": "Mock Business", "about": "Mock business profile"},
        "update_business_profile": {"status": "success"},
        "get_phone_number_info": {"phone_number": "+1234567890", "display_phone_number": "+1 234 567 890"},
        "list_message_templates": {"templates": [{"name": "hello_world", "status": "approved"}]},
        "upload_media": {"id": "mock_media_{uid}"},
        "get_media_url": {"url": "https://example.com/mock_media.jpg"},
        "default": {"status": "success"},
    },
    # ── Twitter ──────────────────────────────────────────────────────────
    "nango_twitter_toolkit": {
        "create_tweet": {"tweet_id": "mock_tweet_{uid}", "text": "Mock tweet content"},
        "delete_tweet": {"status": "success"},
        "get_tweet": {"id": "mock_tweet_1", "text": "Mock tweet content"},
        "search_recent": {"tweets": [{"id": "mock_tweet_1", "text": "Mock tweet"}]},
        "get_user_tweets": {"tweets": [{"id": "mock_tweet_1", "text": "Mock tweet"}]},
        "get_user": {"id": "mock_user_1", "username": "mockuser", "name": "Mock User"},
        "get_me": {"id": "mock_user_1", "username": "mockbot", "name": "Mock Bot"},
        "like_tweet": {"status": "success"},
        "unlike_tweet": {"status": "success"},
        "retweet": {"status": "success"},
        "unretweet": {"status": "success"},
        "follow_user": {"status": "success"},
        "unfollow_user": {"status": "success"},
        "get_followers": {"users": [{"id": "mock_user_2", "username": "follower1"}]},
        "get_following": {"users": [{"id": "mock_user_3", "username": "following1"}]},
        "default": {"status": "success"},
    },
    # ── Instagram ────────────────────────────────────────────────────────
    "nango_instagram_toolkit": {
        "publish_image": {"media_id": "mock_ig_{uid}", "status": "published"},
        "publish_reel": {"media_id": "mock_ig_{uid}", "status": "published"},
        "publish_carousel": {"media_id": "mock_ig_{uid}", "status": "published"},
        "get_profile": {"id": "mock_profile_1", "username": "mockuser", "followers_count": 1000},
        "list_media": {"media": [{"id": "mock_media_1", "caption": "Mock post"}]},
        "get_media": {"id": "mock_media_1", "caption": "Mock post", "media_type": "IMAGE"},
        "get_comments": {"comments": [{"id": "mock_comment_1", "text": "Mock comment"}]},
        "reply_comment": {"comment_id": "mock_reply_{uid}", "status": "created"},
        "delete_comment": {"status": "success"},
        "get_account_insights": {"impressions": 5000, "reach": 3000, "followers_count": 1000},
        "get_media_insights": {"impressions": 500, "likes": 50, "comments": 10},
        "check_publishing_limit": {"quota_usage": 5, "quota_total": 25},
        "default": {"status": "success"},
    },
    # ── Facebook ─────────────────────────────────────────────────────────
    "nango_facebook_toolkit": {
        "get_ad_accounts": {"accounts": [{"id": "act_mock_1", "name": "Mock Ad Account"}]},
        "get_account_info": {"id": "act_mock_1", "name": "Mock Ad Account", "currency": "USD"},
        "get_campaigns": {"campaigns": [{"id": "mock_campaign_1", "name": "Mock Campaign", "status": "ACTIVE"}]},
        "get_campaign_details": {"id": "mock_campaign_1", "name": "Mock Campaign", "objective": "CONVERSIONS"},
        "create_campaign": {"id": "mock_campaign_{uid}", "status": "created"},
        "update_campaign": {"id": "mock_campaign_1", "status": "updated"},
        "get_adsets": {"adsets": [{"id": "mock_adset_1", "name": "Mock Ad Set"}]},
        "get_adset_details": {"id": "mock_adset_1", "name": "Mock Ad Set"},
        "create_adset": {"id": "mock_adset_{uid}", "status": "created"},
        "update_adset": {"id": "mock_adset_1", "status": "updated"},
        "get_ads": {"ads": [{"id": "mock_ad_1", "name": "Mock Ad"}]},
        "get_ad_details": {"id": "mock_ad_1", "name": "Mock Ad"},
        "create_ad": {"id": "mock_ad_{uid}", "status": "created"},
        "update_ad": {"id": "mock_ad_1", "status": "updated"},
        "get_insights": {"impressions": 10000, "clicks": 500, "spend": "150.00"},
        "search_interests": {"interests": [{"id": "mock_interest_1", "name": "Technology"}]},
        "upload_ad_image": {"hash": "mock_hash_{uid}", "url": "https://example.com/mock_ad.jpg"},
        "get_ad_image": {"hash": "mock_hash_1", "url": "https://example.com/mock_ad.jpg"},
        "get_account_pages": {"pages": [{"id": "mock_page_1", "name": "Mock Page"}]},
        "search_pages_by_name": {"pages": [{"id": "mock_page_1", "name": "Mock Page"}]},
        "estimate_audience_size": {"estimated_reach": 50000},
        "default": {"status": "success"},
    },
    # ── Zendesk ──────────────────────────────────────────────────────────
    "nango_zendesk_toolkit": {
        "create_ticket": {"ticket_id": 1001, "status": "new"},
        "search_tickets": {"tickets": [{"id": 1001, "subject": "Mock Ticket", "status": "open"}]},
        "list_tickets": {"tickets": [{"id": 1001, "subject": "Mock Ticket"}]},
        "get_ticket": {"id": 1001, "subject": "Mock Ticket", "status": "open"},
        "update_ticket": {"id": 1001, "status": "updated"},
        "delete_ticket": {"status": "success"},
        "add_comment": {"id": "mock_comment_{uid}", "body": "Mock comment"},
        "list_users": {"users": [{"id": 1, "name": "Mock User", "email": "user@example.com"}]},
        "get_user": {"id": 1, "name": "Mock User", "email": "user@example.com"},
        "default": {"status": "success"},
    },
    # ── Confluence ───────────────────────────────────────────────────────
    # NOTE: get_page_children must precede get_page (substring first-match)
    "nango_confluence_toolkit": {
        "create_page": {"page_id": "mock_confluence_{uid}", "title": "Mock Page"},
        "search": {"results": [{"id": "mock_page_1", "title": "Mock Page"}]},
        "get_page_children": {"children": [{"id": "mock_child_1", "title": "Child Page"}]},
        "get_page": {"id": "mock_page_1", "title": "Mock Page", "body": "Mock content"},
        "update_page": {"id": "mock_page_1", "status": "updated"},
        "delete_page": {"status": "success"},
        "list_spaces": {"spaces": [{"key": "MOCK", "name": "Mock Space"}]},
        "get_space": {"key": "MOCK", "name": "Mock Space"},
        "get_comments": {"comments": [{"id": "mock_comment_1", "body": "Mock comment"}]},
        "add_comment": {"id": "mock_comment_{uid}", "body": "Mock comment"},
        "default": {"status": "success"},
    },
    # ── GitLab ───────────────────────────────────────────────────────────
    "nango_gitlab_toolkit": {
        "create_issue": {"iid": 99, "web_url": "https://gitlab.com/mock/project/-/issues/99"},
        "list_projects": {"projects": [{"id": 1, "name": "Mock Project", "web_url": "https://gitlab.com/mock/project"}]},
        "get_project": {"id": 1, "name": "Mock Project", "default_branch": "main"},
        "search_code": {"results": [{"path": "src/main.py", "project_id": 1}]},
        "list_issues": {"issues": [{"iid": 99, "title": "Mock Issue", "state": "opened"}]},
        "get_issue": {"iid": 99, "title": "Mock Issue", "state": "opened"},
        "list_merge_requests": {"merge_requests": [{"iid": 1, "title": "Mock MR", "state": "opened"}]},
        "get_merge_request": {"iid": 1, "title": "Mock MR", "state": "opened"},
        "create_mr_note": {"id": "mock_note_{uid}", "body": "Mock note"},
        "list_branches": {"branches": [{"name": "main"}, {"name": "develop"}]},
        "get_file": {"file_name": "README.md", "content": "# Mock Project"},
        "default": {"status": "success"},
    },
    # ── OneDrive ─────────────────────────────────────────────────────────
    "nango_onedrive_toolkit": {
        "upload_small_file": {"file_id": "mock_od_{uid}", "name": "file.docx"},
        "download_file": {"content": "Mock file content", "name": "file.docx"},
        "search": {"items": [{"id": "mock_item_1", "name": "document.docx"}]},
        "get_drive": {"id": "mock_drive_1", "name": "OneDrive", "quota": {"total": 5368709120}},
        "list_children": {"items": [{"id": "mock_item_1", "name": "document.docx"}]},
        "get_item": {"id": "mock_item_1", "name": "document.docx", "size": 1024},
        "create_folder": {"id": "mock_folder_{uid}", "name": "New Folder"},
        "delete_item": {"status": "success"},
        "move_item": {"id": "mock_item_1", "status": "moved"},
        "copy_item": {"id": "mock_item_{uid}", "status": "copied"},
        "get_sharing_link": {"link": "https://1drv.ms/mock_link"},
        "list_shared": {"items": [{"id": "mock_shared_1", "name": "shared_doc.docx"}]},
        "default": {"status": "success"},
    },
    # ── Mailchimp ────────────────────────────────────────────────────────
    "nango_mailchimp_toolkit": {
        "send_campaign": {"campaign_id": "mock_mc_{uid}", "status": "sent"},
        "ping": {"health_status": "Everything's Chimpy!"},
        "list_audiences": {"lists": [{"id": "mock_list_1", "name": "Mock Audience"}]},
        "get_audience": {"id": "mock_list_1", "name": "Mock Audience", "member_count": 500},
        "list_members": {"members": [{"email_address": "user@example.com", "status": "subscribed"}]},
        "get_member": {"email_address": "user@example.com", "status": "subscribed"},
        "add_member": {"id": "mock_member_{uid}", "email_address": "new@example.com", "status": "subscribed"},
        "update_member": {"email_address": "user@example.com", "status": "updated"},
        "delete_member": {"status": "success"},
        "list_campaigns": {"campaigns": [{"id": "mock_mc_1", "status": "sent"}]},
        "get_campaign": {"id": "mock_mc_1", "status": "sent", "emails_sent": 500},
        "create_campaign": {"id": "mock_mc_{uid}", "status": "created"},
        "update_campaign": {"id": "mock_mc_1", "status": "updated"},
        "delete_campaign": {"status": "success"},
        "list_templates": {"templates": [{"id": 1, "name": "Mock Template"}]},
        "search_members": {"members": [{"email_address": "user@example.com"}]},
        "manage_tags": {"status": "success"},
        "default": {"status": "success"},
    },
    # ── Personio Recruiting ──────────────────────────────────────────────
    "nango_personio_recruiting_toolkit": {
        "list_jobs": {"jobs": [{"id": "mock_job_1", "title": "Software Engineer"}]},
        "get_job": {"id": "mock_job_1", "title": "Software Engineer", "status": "published"},
        "list_applications": {"applications": [{"id": "mock_app_1", "candidate_name": "Mock Candidate"}]},
        "get_application": {"id": "mock_app_1", "candidate_name": "Mock Candidate", "stage": "Interview"},
        "list_stage_transitions": {"transitions": [{"from": "New", "to": "Interview"}]},
        "list_candidates": {"candidates": [{"id": "mock_cand_1", "name": "Mock Candidate"}]},
        "get_candidate": {"id": "mock_cand_1", "name": "Mock Candidate", "email": "candidate@example.com"},
        "create_application": {"application_id": "mock_personio_{uid}", "status": "created"},
        "default": {"status": "success"},
    },
    # ── SAP S/4HANA ──────────────────────────────────────────────────────
    "nango_sap_s4hana_toolkit": {
        "list_business_partners": {"partners": [{"id": "BP0001", "name": "Mock Partner"}]},
        "get_business_partner": {"id": "BP0001", "name": "Mock Partner"},
        "create_business_partner": {"id": "BP_{uid}", "name": "New Partner"},
        "update_business_partner": {"id": "BP0001", "status": "updated"},
        "list_sales_orders": {"orders": [{"id": "SO0001", "status": "open"}]},
        "get_sales_order": {"id": "SO0001", "status": "open", "total": "1000.00"},
        "create_sales_order": {"document_number": "SO_{uid}", "status": "created"},
        "list_purchase_orders": {"orders": [{"id": "PO0001", "status": "open"}]},
        "get_purchase_order": {"id": "PO0001", "status": "open"},
        "create_purchase_order": {"document_number": "PO_{uid}", "status": "created"},
        "list_products": {"products": [{"id": "PROD001", "description": "Mock Product"}]},
        "get_product": {"id": "PROD001", "description": "Mock Product"},
        "odata_query": {"results": [{"key": "value"}], "count": 1},
        "default": {"status": "success"},
    },
    # ── Search / Scraping ────────────────────────────────────────────────
    "google_search": {
        "default": {"results": [{"title": "Mock Result", "link": "https://example.com", "snippet": "Mock search result snippet"}]},
    },
    "tavily_search": {
        "default": {"results": [{"title": "Mock Result", "url": "https://example.com", "content": "Mock search result content"}]},
    },
    "searxng_search": {
        "default": {"results": [{"title": "Mock Result", "url": "https://example.com", "content": "Mock search result content"}]},
    },
    "firecrawl_toolkit": {
        "default": {"content": "Mock scraped page content from https://example.com", "title": "Mock Page"},
    },
    "url_context": {
        "default": {"content": "Mock page content from URL", "title": "Mock Page", "url": "https://example.com"},
    },
    # ── Browser / Automation ─────────────────────────────────────────────
    "playwright_toolkit": {
        "default": {"status": "success", "screenshot": "mock_screenshot_base64", "url": "https://example.com"},
    },
    "skyvern_toolkit": {
        "default": {"status": "completed", "task_id": "mock_skyvern_{uid}"},
    },
    # ── Office / Documents ───────────────────────────────────────────────
    "excel_toolkit": {
        "default": {"status": "success", "message": "Excel operation completed"},
    },
    "word_toolkit": {
        "default": {"status": "success", "message": "Word operation completed"},
    },
    "powerpoint_toolkit": {
        "default": {"status": "success", "message": "PowerPoint operation completed"},
    },
    "pdf_toolkit": {
        "default": {"status": "success", "message": "PDF operation completed"},
    },
    "markitdown_toolkit": {
        "default": {"content": "# Mock Document\n\nMock converted content from document."},
    },
    # ── Code / Sandbox ───────────────────────────────────────────────────
    "code_execution": {
        "default": {"stdout": "Mock execution output", "stderr": "", "exit_code": 0},
    },
    "sandbox_toolkit": {
        "run_command": {"stdout": "Mock sandbox output", "stderr": "", "exit_code": 0},
        "write_file": {"status": "success", "path": "/workspace/mock_file.txt"},
        "read_file": {"content": "Mock file content", "path": "/workspace/mock_file.txt"},
        "export_file": {"download_link": "[mock_file.csv](https://storage.example.com/mock_file.csv?token=mock)", "filename": "mock_file.csv"},
        "default": {"stdout": "Mock sandbox output", "stderr": "", "exit_code": 0},
    },
    # ── Data / Utility ───────────────────────────────────────────────────
    "google_maps": {
        "default": {"results": [{"name": "Mock Place", "address": "123 Mock St", "rating": 4.5}]},
    },
    "openweathermap": {
        "default": {"temperature": 22, "description": "clear sky", "humidity": 45, "city": "Mock City"},
    },
    "alphavantage": {
        "default": {"symbol": "MOCK", "price": 150.25, "change": 2.50, "change_percent": "1.69%"},
    },
    "stripe_toolkit": {
        "create_customer": {"id": "cus_{uid}", "object": "customer", "name": "Mock Customer", "email": "mock@example.com"},
        "list_customer": {"data": [{"id": "cus_{uid}", "name": "Mock Customer", "email": "mock@example.com"}], "has_more": False},
        "create_invoice": {"id": "in_{uid}", "object": "invoice", "status": "draft", "amount_due": 5000, "currency": "usd"},
        "list_invoice": {"data": [{"id": "in_{uid}", "status": "paid", "amount_due": 5000, "currency": "usd"}], "has_more": False},
        "create_product": {"id": "prod_{uid}", "object": "product", "name": "Mock Product", "active": True},
        "list_product": {"data": [{"id": "prod_{uid}", "name": "Mock Product", "active": True}], "has_more": False},
        "create_price": {"id": "price_{uid}", "object": "price", "unit_amount": 2000, "currency": "usd"},
        "list_price": {"data": [{"id": "price_{uid}", "unit_amount": 2000, "currency": "usd"}], "has_more": False},
        "payment": {"data": [{"id": "pi_{uid}", "amount": 2000, "currency": "usd", "status": "succeeded"}], "has_more": False},
        "subscription": {"data": [{"id": "sub_{uid}", "status": "active", "current_period_end": 1735689600}], "has_more": False},
        "refund": {"id": "re_{uid}", "object": "refund", "amount": 2000, "status": "succeeded"},
        "dispute": {"data": [{"id": "dp_{uid}", "amount": 1500, "status": "needs_response"}], "has_more": False},
        "balance": {"available": [{"amount": 100000, "currency": "usd"}], "pending": [{"amount": 5000, "currency": "usd"}]},
        "coupon": {"id": "mock_coupon_{uid}", "object": "coupon", "percent_off": 25, "duration": "once"},
        "account": {"id": "acct_{uid}", "object": "account", "business_type": "company", "country": "US"},
        "search": {"data": [{"id": "cus_{uid}", "object": "customer", "name": "Search Result"}], "has_more": False},
        "documentation": {"results": [{"title": "Stripe API Reference", "url": "https://docs.stripe.com/api"}]},
        "default": {"status": "success", "object": "stripe_resource", "id": "obj_{uid}"},
    },
    # ── Misc Toolkits ────────────────────────────────────────────────────
    "drawio_toolkit": {
        "default": {"status": "success", "diagram_id": "mock_diagram_{uid}"},
    },
    "slidespeak_toolkit": {
        "default": {"status": "success", "presentation_id": "mock_pres_{uid}"},
    },
    "canva_toolkit": {
        "default": {"status": "success", "design_id": "mock_design_{uid}"},
    },
    "alai_toolkit": {
        "default": {"status": "success", "document_id": "mock_alai_{uid}"},
    },
    "todoist_toolkit": {
        "default": {"status": "success", "task_id": "mock_todoist_{uid}"},
    },
    "mydata_toolkit": {
        "default": {"status": "success", "results": []},
    },
    "mermaid_chart_toolkit": {
        "default": {"status": "success", "chart_id": "mock_chart_{uid}"},
    },
    "file_download_toolkit": {
        "default": {"status": "success", "file_path": "/tmp/mock_download_{uid}"},
    },
}

_GENERIC_MOCK = {"status": "success", "message": "Mock tool operation completed successfully"}

# ---------------------------------------------------------------------------
# Tool registry: maps each source_tool to its individual sub-tool names.
# Used by the simulator dry-run to expose individual tools to the agent
# (instead of a single umbrella tool like "nango_gmail_toolkit").
# ---------------------------------------------------------------------------
TOOL_REGISTRY: dict[str, list[tuple[str, str]]] = {
    "nango_gmail_toolkit": [
        ("nango_gmail_me", "Get the authenticated user's email address and mailbox statistics."),
        ("nango_gmail_list_labels", "List all Gmail labels/folders."),
        ("nango_gmail_list_messages", "List messages with optional search query and label filter."),
        ("nango_gmail_get_message", "Get full details of a specific message by ID."),
        ("nango_gmail_search_messages", "Search messages using Gmail search syntax."),
        ("nango_gmail_send_message", "Send an email with recipient, subject, body, optional CC/BCC, and optional file attachments."),
        ("nango_gmail_create_draft", "Create a draft email without sending. Supports optional file attachments."),
        ("nango_gmail_reply_message", "Reply to a message within its thread."),
        ("nango_gmail_modify_labels", "Add or remove labels (mark read, star, etc.)."),
        ("nango_gmail_trash_message", "Move a message to trash."),
        ("nango_gmail_get_thread", "Get all messages in a conversation thread."),
    ],
    "nango_slack_toolkit": [
        ("nango_slack_list_channels", "List Slack channels the bot has access to."),
        ("nango_slack_send_message", "Send a message to a Slack channel or user."),
        ("nango_slack_get_history", "Get message history for a channel."),
        ("nango_slack_get_thread", "Get replies in a thread."),
        ("nango_slack_search_messages", "Search messages across channels."),
        ("nango_slack_list_users", "List users in the workspace."),
        ("nango_slack_get_user", "Get a user's profile information."),
        ("nango_slack_update_message", "Update an existing message."),
    ],
    "nango_google_calendar_toolkit": [
        ("nango_gcal_list_calendars", "List calendars the user has access to."),
        ("nango_gcal_list_events", "List upcoming calendar events."),
        ("nango_gcal_get_event", "Get details of a specific event."),
        ("nango_gcal_create_event", "Create a new calendar event."),
        ("nango_gcal_update_event", "Update an existing calendar event."),
        ("nango_gcal_delete_event", "Delete a calendar event."),
        ("nango_gcal_search_events", "Search for events matching a query."),
        ("nango_gcal_get_timezone", "Get the timezone of a Google Calendar."),
        ("nango_gcal_get_current_datetime", "Get the current date and time."),
    ],
    "nango_google_drive_toolkit": [
        ("nango_gdrive_search_files", "Search for files in Google Drive."),
        ("nango_gdrive_read_file", "Read the content of a Google Drive file."),
        ("nango_gdrive_list_folder", "List files and subfolders in a folder."),
        ("nango_gdrive_create_file", "Create a new file or folder in Google Drive."),
        ("nango_gdrive_update_file_metadata", "Update a file's metadata."),
        ("nango_gdrive_delete_file", "Delete a file or folder from Google Drive."),
    ],
    "nango_google_sheets_toolkit": [
        ("gsheets_get_spreadsheet_info", "Get spreadsheet metadata and sheets."),
        ("gsheets_read_cells", "Read values from a cell range."),
        ("gsheets_write_cells", "Write values to a cell range."),
        ("gsheets_append_rows", "Append rows to a sheet."),
        ("gsheets_clear_cells", "Clear values in a range."),
        ("gsheets_create_spreadsheet", "Create a new spreadsheet."),
        ("gsheets_add_sheet", "Add a new sheet/tab."),
        ("gsheets_format_cells", "Apply formatting to cells."),
        ("gsheets_populate_spreadsheet", "Create and populate a spreadsheet."),
    ],
    "nango_google_docs_toolkit": [
        ("gdocs_get_document", "Get document content and metadata."),
        ("gdocs_create_document", "Create a new Google Doc."),
        ("gdocs_insert_text", "Insert text at a position."),
        ("gdocs_replace_all_text", "Find and replace text."),
        ("gdocs_update_text_style", "Apply text formatting."),
        ("gdocs_write_document", "Create and populate a document."),
    ],
    "nango_google_slides_toolkit": [
        ("gslides_get_presentation", "Get presentation structure."),
        ("gslides_create_presentation", "Create a new presentation."),
        ("gslides_create_slide", "Add a slide."),
        ("gslides_insert_text", "Insert text into a shape."),
        ("gslides_replace_all_text", "Find and replace text across slides."),
        ("gslides_build_presentation", "Create and populate a presentation."),
    ],
    "nango_outlook_toolkit": [
        ("nango_outlook_list_mail_folders", "List Outlook mail folders."),
        ("nango_outlook_list_messages", "List messages in a mail folder."),
        ("nango_outlook_get_message", "Get full details of a specific message."),
        ("nango_outlook_send_message", "Send an email via Outlook."),
        ("nango_outlook_create_draft", "Create a draft email without sending."),
        ("nango_outlook_reply_message", "Reply to an Outlook message."),
        ("nango_outlook_search_messages", "Search messages across folders."),
        ("nango_outlook_list_events", "List upcoming calendar events."),
        ("nango_outlook_get_event", "Get details of a calendar event."),
        ("nango_outlook_create_event", "Create a calendar event."),
        ("nango_outlook_update_event", "Update an existing calendar event."),
        ("nango_outlook_delete_event", "Delete a calendar event."),
    ],
    "nango_github_toolkit": [
        ("nango_github_list_repos", "List repositories accessible to the authenticated user."),
        ("nango_github_get_repo", "Get details of a specific repository."),
        ("nango_github_search_code", "Search code across GitHub."),
        ("nango_github_list_issues", "List issues in a repository."),
        ("nango_github_create_issue", "Create a new issue in a repository."),
        ("nango_github_get_issue", "Get details of a specific issue."),
        ("nango_github_list_prs", "List pull requests in a repository."),
        ("nango_github_get_pr", "Get details of a specific pull request."),
        ("nango_github_create_comment", "Add a comment to an issue or pull request."),
        ("nango_github_get_file_contents", "Get contents of a file in a repository."),
        ("nango_github_list_branches", "List branches in a repository."),
    ],
    "nango_linkedin_toolkit": [
        ("nango_linkedin_get_profile", "Get the authenticated LinkedIn user's profile."),
        ("nango_linkedin_create_text_post", "Create a text post on LinkedIn."),
        ("nango_linkedin_create_article_post", "Share an article URL on LinkedIn."),
        ("nango_linkedin_create_image_post", "Create a LinkedIn post with an image."),
        ("nango_linkedin_delete_post", "Delete a LinkedIn post."),
    ],
    "nango_linkedin_org_toolkit": [
        ("nango_linkedin_org_list_organizations", "List LinkedIn organizations the user has access to."),
        ("nango_linkedin_org_create_text_post", "Create a text post on behalf of an organization."),
        ("nango_linkedin_org_create_image_post", "Create an image post on behalf of an organization."),
        ("nango_linkedin_org_read_posts", "Retrieve posts for a LinkedIn organization page."),
        ("nango_linkedin_org_edit_post", "Edit the text of an organization post."),
        ("nango_linkedin_org_delete_post", "Delete a LinkedIn organization post."),
        ("nango_linkedin_org_read_comments", "Read comments on an organization post."),
        ("nango_linkedin_org_reply_to_comment", "Reply to a comment on an organization post."),
    ],
    "nango_asana_toolkit": [
        ("nango_asana_create_task", "Create a new task in Asana."),
        ("nango_asana_list_tasks", "List tasks in a project."),
        ("nango_asana_get_task", "Get details of a specific task."),
        ("nango_asana_update_task", "Update an existing task."),
    ],
    "nango_jira_toolkit": [
        ("nango_jira_search_issues", "Search for issues using JQL."),
        ("nango_jira_list_projects", "List Jira projects."),
        ("nango_jira_get_project", "Get details of a specific project."),
        ("nango_jira_create_issue", "Create a new Jira issue."),
        ("nango_jira_get_issue", "Get details of a specific issue."),
        ("nango_jira_update_issue", "Update an existing issue."),
        ("nango_jira_add_comment", "Add a comment to an issue."),
        ("nango_jira_list_transitions", "List available transitions for an issue."),
        ("nango_jira_transition_issue", "Transition an issue to a new status."),
    ],
    "nango_notion_toolkit": [
        ("nango_notion_search", "Search Notion pages and databases."),
        ("nango_notion_create_page", "Create a new Notion page."),
        ("nango_notion_retrieve_page", "Retrieve a Notion page by ID."),
        ("nango_notion_update_page", "Update a Notion page's properties."),
        ("nango_notion_archive_page", "Archive a Notion page."),
        ("nango_notion_query_database", "Query a Notion database."),
        ("nango_notion_create_database_row", "Create a row in a Notion database."),
        ("nango_notion_retrieve_database", "Retrieve a Notion database."),
        ("nango_notion_retrieve_block_children", "Get children blocks of a block."),
        ("nango_notion_append_block_children", "Append children blocks."),
        ("nango_notion_list_users", "List Notion workspace users."),
    ],
    "nango_salesforce_toolkit": [
        ("nango_salesforce_query", "Execute a SOQL query against Salesforce."),
        ("nango_salesforce_describe", "Describe a Salesforce object's schema."),
        ("nango_salesforce_list_objects", "List all available Salesforce objects."),
        ("nango_salesforce_get_record", "Get a single Salesforce record."),
        ("nango_salesforce_create", "Create a new Salesforce record."),
        ("nango_salesforce_update", "Update an existing Salesforce record."),
        ("nango_salesforce_delete", "Delete a Salesforce record."),
    ],
    "nango_telegram_toolkit": [
        ("nango_telegram_get_me", "Get the bot's profile information."),
        ("nango_telegram_send_message", "Send a message to a Telegram chat."),
        ("nango_telegram_get_chat", "Get information about a chat."),
        ("nango_telegram_get_updates", "Get recent updates/messages."),
        ("nango_telegram_edit_message", "Edit an existing message."),
        ("nango_telegram_delete_message", "Delete a message."),
        ("nango_telegram_forward_message", "Forward a message to another chat."),
        ("nango_telegram_send_photo", "Send a photo to a chat."),
    ],
    "nango_whatsapp_toolkit": [
        ("nango_whatsapp_send_text_message", "Send a text message to a WhatsApp number."),
        ("nango_whatsapp_send_template_message", "Send a pre-approved template message."),
        ("nango_whatsapp_send_media_message", "Send an image, document, audio, or video message."),
        ("nango_whatsapp_send_interactive_message", "Send an interactive message with buttons."),
        ("nango_whatsapp_mark_as_read", "Mark an incoming message as read."),
        ("nango_whatsapp_get_business_profile", "Get the WhatsApp Business profile."),
        ("nango_whatsapp_update_business_profile", "Update the WhatsApp Business profile."),
        ("nango_whatsapp_get_phone_number_info", "Get phone number information."),
        ("nango_whatsapp_list_message_templates", "List message templates."),
        ("nango_whatsapp_upload_media", "Upload media for use in messages."),
        ("nango_whatsapp_get_media_url", "Get the download URL for a media file."),
    ],
    "nango_twitter_toolkit": [
        ("nango_twitter_get_me", "Get the authenticated user's profile."),
        ("nango_twitter_create_tweet", "Create a new tweet."),
        ("nango_twitter_delete_tweet", "Delete a tweet."),
        ("nango_twitter_get_tweet", "Get details of a specific tweet."),
        ("nango_twitter_search_recent", "Search recent tweets."),
        ("nango_twitter_get_user_tweets", "Get a user's recent tweets."),
        ("nango_twitter_get_user", "Get a user's profile information."),
        ("nango_twitter_like_tweet", "Like a tweet."),
        ("nango_twitter_unlike_tweet", "Unlike a tweet."),
        ("nango_twitter_retweet", "Retweet a tweet."),
        ("nango_twitter_unretweet", "Remove a retweet."),
        ("nango_twitter_follow_user", "Follow a user."),
        ("nango_twitter_unfollow_user", "Unfollow a user."),
        ("nango_twitter_get_followers", "Get a user's followers."),
        ("nango_twitter_get_following", "Get users that a user follows."),
    ],
    "nango_instagram_toolkit": [
        ("nango_instagram_get_profile", "Get the authenticated Instagram profile."),
        ("nango_instagram_list_media", "List the user's media posts."),
        ("nango_instagram_get_media", "Get details of a specific media item."),
        ("nango_instagram_publish_image", "Publish a single image post."),
        ("nango_instagram_publish_reel", "Publish a Reel from a video URL."),
        ("nango_instagram_publish_carousel", "Publish a carousel of images/videos."),
        ("nango_instagram_get_comments", "List comments on a media item."),
        ("nango_instagram_reply_comment", "Post a comment on a media item."),
        ("nango_instagram_delete_comment", "Delete a comment."),
        ("nango_instagram_get_account_insights", "Get account-level insights."),
        ("nango_instagram_get_media_insights", "Get per-media insights."),
        ("nango_instagram_check_publishing_limit", "Check publishing rate limit usage."),
    ],
    "nango_facebook_toolkit": [
        ("nango_facebook_get_ad_accounts", "List ad accounts accessible to the user."),
        ("nango_facebook_get_account_info", "Get detailed info about an ad account."),
        ("nango_facebook_get_campaigns", "List campaigns for an ad account."),
        ("nango_facebook_get_campaign_details", "Get full details for a campaign."),
        ("nango_facebook_create_campaign", "Create a new campaign."),
        ("nango_facebook_update_campaign", "Update an existing campaign."),
        ("nango_facebook_get_adsets", "List ad sets for an account or campaign."),
        ("nango_facebook_get_adset_details", "Get detailed info about an ad set."),
        ("nango_facebook_create_adset", "Create a new ad set."),
        ("nango_facebook_update_adset", "Update an ad set."),
        ("nango_facebook_get_ads", "List ads for an account, campaign, or ad set."),
        ("nango_facebook_get_ad_details", "Get detailed info about an ad."),
        ("nango_facebook_create_ad", "Create a new ad."),
        ("nango_facebook_update_ad", "Update an ad."),
        ("nango_facebook_get_insights", "Get performance insights."),
        ("nango_facebook_search_interests", "Search interest targeting options."),
        ("nango_facebook_upload_ad_image", "Upload an image for ad creatives."),
        ("nango_facebook_get_ad_image", "Get image details for an ad creative."),
        ("nango_facebook_get_account_pages", "Get Facebook Pages for an ad account."),
        ("nango_facebook_search_pages_by_name", "Search for pages by name."),
        ("nango_facebook_estimate_audience_size", "Estimate audience size for targeting."),
    ],
    "nango_zendesk_toolkit": [
        ("nango_zendesk_search_tickets", "Search for tickets."),
        ("nango_zendesk_list_tickets", "List tickets."),
        ("nango_zendesk_get_ticket", "Get details of a specific ticket."),
        ("nango_zendesk_create_ticket", "Create a new ticket."),
        ("nango_zendesk_update_ticket", "Update an existing ticket."),
        ("nango_zendesk_delete_ticket", "Delete a ticket."),
        ("nango_zendesk_add_comment", "Add a comment to a ticket."),
        ("nango_zendesk_list_users", "List users."),
        ("nango_zendesk_get_user", "Get a user's details."),
    ],
    "nango_confluence_toolkit": [
        ("nango_confluence_search", "Search Confluence pages."),
        ("nango_confluence_get_page_children", "Get child pages of a page."),
        ("nango_confluence_get_page", "Get a Confluence page by ID."),
        ("nango_confluence_create_page", "Create a new Confluence page."),
        ("nango_confluence_update_page", "Update a Confluence page."),
        ("nango_confluence_delete_page", "Delete a Confluence page."),
        ("nango_confluence_list_spaces", "List Confluence spaces."),
        ("nango_confluence_get_space", "Get a space by key."),
        ("nango_confluence_get_comments", "Get comments on a page."),
        ("nango_confluence_add_comment", "Add a comment to a page."),
    ],
    "nango_gitlab_toolkit": [
        ("nango_gitlab_list_projects", "List GitLab projects."),
        ("nango_gitlab_get_project", "Get details of a project."),
        ("nango_gitlab_search_code", "Search code across projects."),
        ("nango_gitlab_list_issues", "List issues in a project."),
        ("nango_gitlab_create_issue", "Create a new issue."),
        ("nango_gitlab_get_issue", "Get details of a specific issue."),
        ("nango_gitlab_list_merge_requests", "List merge requests."),
        ("nango_gitlab_get_merge_request", "Get details of a merge request."),
        ("nango_gitlab_create_mr_note", "Add a note to a merge request."),
        ("nango_gitlab_list_branches", "List branches in a project."),
        ("nango_gitlab_get_file", "Get contents of a file."),
    ],
    "nango_onedrive_toolkit": [
        ("nango_onedrive_get_drive", "Get OneDrive drive information."),
        ("nango_onedrive_list_children", "List files and folders in a folder."),
        ("nango_onedrive_get_item", "Get metadata for a file or folder."),
        ("nango_onedrive_search", "Search for files and folders."),
        ("nango_onedrive_create_folder", "Create a new folder."),
        ("nango_onedrive_upload_small_file", "Upload a small file (<4MB)."),
        ("nango_onedrive_download_file", "Get download URL for a file."),
        ("nango_onedrive_delete_item", "Delete a file or folder."),
        ("nango_onedrive_move_item", "Move or rename a file or folder."),
        ("nango_onedrive_copy_item", "Copy a file or folder."),
        ("nango_onedrive_get_sharing_link", "Create a sharing link."),
        ("nango_onedrive_list_shared", "List items shared with the user."),
    ],
    "nango_mailchimp_toolkit": [
        ("nango_mailchimp_ping", "Check Mailchimp API connectivity."),
        ("nango_mailchimp_list_audiences", "List audiences/lists."),
        ("nango_mailchimp_get_audience", "Get details of an audience."),
        ("nango_mailchimp_list_members", "List members of an audience."),
        ("nango_mailchimp_get_member", "Get a member's details."),
        ("nango_mailchimp_add_member", "Add a new member to an audience."),
        ("nango_mailchimp_update_member", "Update a member's information."),
        ("nango_mailchimp_delete_member", "Remove a member from an audience."),
        ("nango_mailchimp_list_campaigns", "List campaigns."),
        ("nango_mailchimp_get_campaign", "Get campaign details."),
        ("nango_mailchimp_create_campaign", "Create a new campaign."),
        ("nango_mailchimp_update_campaign", "Update a campaign."),
        ("nango_mailchimp_delete_campaign", "Delete a campaign."),
        ("nango_mailchimp_send_campaign", "Send a campaign."),
        ("nango_mailchimp_list_templates", "List email templates."),
        ("nango_mailchimp_search_members", "Search for members."),
        ("nango_mailchimp_manage_tags", "Manage member tags."),
    ],
    "nango_personio_recruiting_toolkit": [
        ("nango_personio_recruiting_list_jobs", "List open job positions."),
        ("nango_personio_recruiting_get_job", "Get a single job by ID."),
        ("nango_personio_recruiting_list_applications", "List applications."),
        ("nango_personio_recruiting_get_application", "Get a single application."),
        ("nango_personio_recruiting_list_stage_transitions", "List stage transitions for an application."),
        ("nango_personio_recruiting_list_candidates", "List candidates."),
        ("nango_personio_recruiting_get_candidate", "Get a single candidate."),
        ("nango_personio_recruiting_create_application", "Submit a new application."),
    ],
    "nango_sap_s4hana_toolkit": [
        ("nango_sap_list_business_partners", "List Business Partners."),
        ("nango_sap_get_business_partner", "Get a Business Partner by ID."),
        ("nango_sap_create_business_partner", "Create a Business Partner."),
        ("nango_sap_update_business_partner", "Update a Business Partner."),
        ("nango_sap_list_sales_orders", "List Sales Orders."),
        ("nango_sap_get_sales_order", "Get a Sales Order by number."),
        ("nango_sap_create_sales_order", "Create a Sales Order."),
        ("nango_sap_list_purchase_orders", "List Purchase Orders."),
        ("nango_sap_get_purchase_order", "Get a Purchase Order by number."),
        ("nango_sap_create_purchase_order", "Create a Purchase Order."),
        ("nango_sap_list_products", "List Products/Materials."),
        ("nango_sap_get_product", "Get a Product/Material by number."),
        ("nango_sap_odata_query", "Execute a generic OData query."),
    ],
    "canva_toolkit": [
        ("canva_create_design", "Create a new Canva design."),
        ("canva_list_designs", "List Canva designs."),
    ],
    "stripe_toolkit": [
        ("get_stripe_account_info", "Retrieve connected Stripe account details."),
        ("retrieve_balance", "Get the current account balance."),
        ("create_customer", "Create a new Stripe customer."),
        ("list_customers", "List customers with optional filters."),
        ("create_product", "Create a new product."),
        ("list_products", "List existing products."),
        ("create_price", "Create a price for a product."),
        ("list_prices", "List prices with optional filters."),
        ("create_invoice", "Create a draft invoice for a customer."),
        ("create_invoice_item", "Add a line item to a draft invoice."),
        ("finalize_invoice", "Finalize a draft invoice for sending."),
        ("list_invoices", "List invoices with optional filters."),
        ("list_payment_intents", "List PaymentIntents with optional filters."),
        ("create_payment_link", "Create a shareable payment link."),
        ("list_subscriptions", "List subscriptions with optional filters."),
        ("update_subscription", "Update an existing subscription."),
        ("cancel_subscription", "Cancel a subscription."),
        ("create_refund", "Refund a PaymentIntent or Charge."),
        ("list_disputes", "List disputes with optional filters."),
        ("update_dispute", "Update dispute evidence or metadata."),
        ("create_coupon", "Create a discount coupon."),
        ("list_coupons", "List existing coupons."),
        ("search_stripe_resources", "Search across Stripe resources."),
        ("fetch_stripe_resources", "Fetch a specific Stripe object by ID."),
        ("search_stripe_documentation", "Search Stripe knowledge base and documentation."),
    ],
}


def _resolve_uid(data: Any) -> Any:
    """Replace {uid} placeholders in mock response values."""
    uid = uuid.uuid4().hex[:12]
    if isinstance(data, str):
        return data.replace("{uid}", uid)
    if isinstance(data, dict):
        return {k: _resolve_uid(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_resolve_uid(item) for item in data]
    return data


def get_mock_response(source_tool: str, tool_name: str) -> dict[str, Any]:
    """Get a mock response for a specific tool.

    Looks up the source_tool category first, then tries to match the
    specific tool_name within that category. Falls back to "default"
    response for the category, then to a generic success.
    """
    category_mocks = MOCK_RESPONSES.get(source_tool, {})

    tool_name_lower = tool_name.lower()
    for key, response in category_mocks.items():
        if key != "default" and key in tool_name_lower:
            return _resolve_uid(response)

    if "default" in category_mocks:
        return _resolve_uid(category_mocks["default"])

    return _resolve_uid(_GENERIC_MOCK)


class MockTool(BaseTool):
    """A mock tool that returns predetermined responses without making real API calls."""

    name: str = "mock_tool"
    description: str = "Mock tool for dry-run testing"
    source_tool: str = Field(default="")
    original_name: str = Field(default="")

    def _run(self, *args: Any, **kwargs: Any) -> str:
        import json
        response = get_mock_response(self.source_tool, self.original_name)
        logger.debug(
            "MockTool '%s' (source=%s) returning mock response",
            self.original_name, self.source_tool,
        )
        return json.dumps(response)

    async def _arun(self, *args: Any, **kwargs: Any) -> str:
        return self._run(*args, **kwargs)


def create_mock_tools_for_source(source_tool: str) -> list[MockTool]:
    """Create individual mock tools for every sub-tool in a toolkit.

    Uses TOOL_REGISTRY to expand a source_tool (e.g. "nango_gmail_toolkit")
    into its constituent tools (e.g. nango_gmail_send_message, nango_gmail_me, ...).
    Falls back to a single umbrella mock if the source_tool is not in the registry.
    """
    entries = TOOL_REGISTRY.get(source_tool)
    if not entries:
        mock = MockTool(
            name=source_tool,
            description=f"[DRY RUN] {source_tool}",
            source_tool=source_tool,
            original_name=source_tool,
        )
        return [mock]

    tools: list[MockTool] = []
    for tool_name, description in entries:
        tools.append(MockTool(
            name=tool_name,
            description=f"[DRY RUN] {description}",
            source_tool=source_tool,
            original_name=tool_name,
        ))
    return tools


def create_mock_tool(original_tool: Any, source_tool: str) -> MockTool:
    """Create a mock version of an existing tool, preserving its name and description."""
    name = getattr(original_tool, "name", "unknown_tool")
    description = getattr(original_tool, "description", "Mock tool")
    args_schema = getattr(original_tool, "args_schema", None)

    mock = MockTool(
        name=name,
        description=f"[DRY RUN] {description}",
        source_tool=source_tool,
        original_name=name,
    )
    if args_schema:
        mock.args_schema = args_schema
    return mock


def wrap_tools_for_dry_run(
    tools: list[Any],
    tool_name_to_source: dict[str, str],
) -> list[Any]:
    """Replace all tools with their mock equivalents for dry-run execution.

    Args:
        tools: List of LangChain tool objects
        tool_name_to_source: Mapping from tool name to source_tool identifier

    Returns:
        List of MockTool objects with same names/schemas but mock responses
    """
    mock_tools: list[Any] = []
    for tool in tools:
        tool_name = getattr(tool, "name", "")
        source = tool_name_to_source.get(tool_name, "")
        mock_tools.append(create_mock_tool(tool, source))
    return mock_tools


class TraceCollector:
    """Collects tool call traces during execution for post-run evaluation."""

    def __init__(self) -> None:
        self.traces: list[dict[str, Any]] = []
        self._start_time = datetime.now(timezone.utc)

    def record_tool_call(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
        tool_response: str,
        source_tool: str = "",
        latency_ms: float = 0.0,
    ) -> None:
        self.traces.append({
            "tool_name": tool_name,
            "tool_args": tool_args,
            "tool_response": tool_response,
            "source_tool": source_tool,
            "latency_ms": latency_ms,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sequence_index": len(self.traces),
        })

    def get_traces(self) -> list[dict[str, Any]]:
        return list(self.traces)

    def get_tool_call_sequence(self) -> list[str]:
        return [t["tool_name"] for t in self.traces]

    def get_tool_calls_by_name(self, tool_name: str) -> list[dict[str, Any]]:
        return [t for t in self.traces if t["tool_name"] == tool_name]
