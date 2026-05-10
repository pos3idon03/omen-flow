-- Ensure LinkedIn toolkit exists as a built-in MCP tool.

INSERT INTO public.tools (
    id,
    name,
    description,
    instructions,
    source_tool,
    url,
    api_key,
    transport,
    tool_type,
    auth_method
)
SELECT
    gen_random_uuid(),
    'LinkedIn',
    'Post content, manage comments, react to posts, and access profiles on LinkedIn via OAuth 2.0.',
    E'## AVAILABLE TOOLS\n\n### Profile\n- **get_my_profile**: Get your LinkedIn profile (name, email, picture).\n- **get_profile_by_id**: Get a profile by person ID (restricted access).\n\n### Posts\n- **create_text_post**: Create a text-only post. Args: text, visibility (PUBLIC/CONNECTIONS).\n- **create_article_post**: Share a link with commentary. Args: text, article_url, title, description, visibility.\n- **get_my_posts**: List your recent posts. Args: count (max 100).\n- **delete_post**: Delete a post by URN.\n\n### Comments\n- **create_comment**: Comment on a post. Args: post_urn, text.\n- **get_comments**: List comments on a post. Args: post_urn, count.\n- **delete_comment**: Delete a comment by URN.\n\n### Reactions\n- **react_to_post**: React to a post. Args: post_urn, reaction_type (LIKE/CELEBRATE/SUPPORT/LOVE/INSIGHTFUL/FUNNY).\n- **get_reactions**: List reactions on a post. Args: post_urn, count.\n\n### Organizations\n- **get_organization**: Get company page details by org ID.\n- **create_org_post**: Post on behalf of an organization. Args: org_id, text, visibility.\n\n## BEST PRACTICES\n- Always confirm with the user before posting or deleting content.\n- Use get_my_profile first to identify the authenticated user.\n- For articles, include a descriptive title and summary.',
    'linkedin_toolkit',
    '',
    '',
    'http',
    'mcp',
    'none'
WHERE NOT EXISTS (
    SELECT 1
    FROM public.tools
    WHERE source_tool = 'linkedin_toolkit'
);

UPDATE public.tools
SET
    name = 'LinkedIn',
    description = 'Post content, manage comments, react to posts, and access profiles on LinkedIn via OAuth 2.0.',
    transport = 'http',
    tool_type = 'mcp',
    auth_method = 'none'
WHERE source_tool = 'linkedin_toolkit';

NOTIFY pgrst, 'reload schema';
