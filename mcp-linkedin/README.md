# MCP LinkedIn

An MCP (Model Context Protocol) server that wraps the LinkedIn API, enabling AI agents to post content, manage comments, react to posts, and access profile information via OAuth 2.0.

## Features

- **OAuth 2.0**: 3-legged authorization code flow with automatic token refresh
- **Posts**: Create text posts, share articles, list and delete posts
- **Comments**: Create, list, and delete comments on posts
- **Reactions**: React to posts (like, celebrate, support, etc.)
- **Profiles**: Access authenticated user profile and organization pages
- **Organizations**: Read org details and post on behalf of company pages

## Quick Start

1. Register an app at [LinkedIn Developer Portal](https://www.linkedin.com/developers/apps)
2. Set environment variables:
   ```
   LINKEDIN_CLIENT_ID=your_client_id
   LINKEDIN_CLIENT_SECRET=your_client_secret
   LINKEDIN_REDIRECT_URI=http://localhost:8025/auth/callback
   ```
3. Run with Docker Compose:
   ```bash
   docker compose up mcp-linkedin
   ```
4. Authenticate via `GET http://localhost:8025/auth/start`

## Auth Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/auth/status` | GET | Check authentication status |
| `/auth/start` | GET | Get LinkedIn authorization URL |
| `/auth/callback` | GET | OAuth callback (LinkedIn redirects here) |
| `/auth/refresh` | POST | Manually refresh access token |
| `/auth/logout` | POST | Clear stored tokens |

## MCP Tools

The server exposes tools via the MCP streamable HTTP transport mounted at `/`.

| Tool | Description |
|------|-------------|
| `get_my_profile` | Get the authenticated user's LinkedIn profile |
| `get_profile_by_id` | Get a profile by person ID |
| `create_text_post` | Create a text-only LinkedIn post |
| `create_article_post` | Share a link/article on LinkedIn |
| `get_my_posts` | Get the authenticated user's recent posts |
| `delete_post` | Delete a LinkedIn post |
| `create_comment` | Comment on a post |
| `get_comments` | Get comments on a post |
| `delete_comment` | Delete a comment |
| `react_to_post` | React to a post (LIKE, CELEBRATE, etc.) |
| `get_reactions` | Get reactions on a post |
| `get_organization` | Get organization/company page details |
| `create_org_post` | Post on behalf of an organization |
