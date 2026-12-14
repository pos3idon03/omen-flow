-- Bring the built-in search tools in the database up to date with their files in
-- app/features/tools/instructions. The seeder adds a missing tool but never changes
-- one that exists. The app shows the stored texts, and agents are given the stored
-- instructions, so without this both would keep the old ones.
-- One statement, safe to repeat; needs no outer transaction (migrate.sh wraps it in
-- one). The collected schema of deployment/scripts holds no rows, so it has no copy
-- of this: apply this file by hand to a hosted database that has these tools.
--
-- People can edit these texts in the app. Description and instructions are replaced
-- one by one, each only where it is still the text that was shipped before (there
-- was one, since the first commit). Spaces and line breaks at its end do not count.
--
-- Only rows without an address are built-in. One with an address is a server that
-- somebody added, also when it names the same source_tool, and stays as it is.
--
-- The version history of a tool is a git repository of the backend, not a table, so
-- nothing is added to it here. The seeder adds nothing there either.
-- Only data changes, so PostgREST need not reload its schema.
WITH shipped (source_tool, old_description, new_description, old_instructions, new_instructions) AS (VALUES
  -- searxng_search: description before, description now, instructions before, instructions now
  ('searxng_search',
$t$Privacy-respecting meta-search engine that aggregates results from multiple search engines (Google, Bing, DuckDuckGo, Wikipedia, Wolfram Alpha, etc.). Use for general web search queries. For specialized searches, use the dedicated academic, news, image, or discussion search tools.$t$,
$t$Search the web with the app's own search engine, SearXNG, which asks several engines at once. Use for general web search queries. For specialized searches, use the dedicated academic, news, image, or discussion search tools.$t$,
$t$Use this tool for general web search queries. Provide a natural language search query as input.
The tool aggregates results from multiple search engines including Google, Bing, DuckDuckGo, Wikipedia, and Wolfram Alpha.
Returns up to 15 results, each with a title, snippet, and source URL.
For academic/scientific searches, prefer the SearxNG Academic Search tool instead.
For recent news, prefer the SearxNG News Search tool instead.
For image lookups, prefer the SearxNG Image Search tool instead.
For community discussions and Q&A, prefer the SearxNG Discussion Search tool instead.
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$,
$t$Use this tool for general web search queries. Provide a natural language search query as input.
Returns up to 15 results, each with a title, a snippet, the date of publication when it is known, and a source URL.
Snippets are short and can be cut or out of date. When you have the tool read_web_pages, read the best links with it before you answer.
For current topics set time_range to day, week, month or year, so that old pages are left out. Without results, try again with a longer time or without it.
A last line names engines that did not answer. When no engine answered, say that the search did not work, not that there is nothing to find.
For academic/scientific searches, prefer the SearxNG Academic Search tool instead.
For recent news, prefer the SearxNG News Search tool instead.
For image lookups, prefer the SearxNG Image Search tool instead.
For community discussions and Q&A, prefer the SearxNG Discussion Search tool instead.
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$),
  -- searxng_news_search: description before, description now, instructions before, instructions now
  ('searxng_news_search',
$t$Search recent news articles and current events across Google News, Bing News, and other news aggregators. Returns headlines, summaries, publication dates, and source URLs.$t$,
$t$Search news articles and current events with several news engines at once. Returns headlines, snippets, publication dates when known, and source URLs, the newest first.$t$,
$t$Use this tool to search for recent news articles and current events.
Provide a news query as input — can be a topic, event, person, or organization.
Results come from news-specific engines: Google News, Bing News, and DuckDuckGo.
Each result includes the headline, snippet, publication date when available, and a direct source URL.
For time-sensitive queries, include date references in your query (e.g. 'AI regulation 2026' or 'latest developments in quantum computing').
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$,
$t$Use this tool to search for recent news articles and current events.
Provide a news query as input — can be a topic, event, person, or organization.
Each result includes the headline, a snippet, the publication date or 'date unknown', and a direct source URL. The newest come first.
Snippets are short and can be cut or out of date. When you have the tool read_web_pages, read the best links with it before you answer.
For current topics set time_range to day, week, month or year. Articles without a date are kept, so check their date before you call them recent.
A last line names engines that did not answer. When no engine answered, say that the search did not work, not that there is no news.
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$),
  -- searxng_academic_search: description before, description now, instructions before, instructions now
  ('searxng_academic_search',
$t$Search academic papers, journals, and scientific literature across Google Scholar, arXiv, PubMed, Semantic Scholar, and Crossref. Returns titles, abstracts, authors, publication dates, and source URLs.$t$,
$t$Search academic papers, journals, and scientific literature on arXiv, PubMed, Semantic Scholar and Crossref. Returns titles, abstracts, publication dates when known, and source URLs.$t$,
$t$Use this tool to search for academic papers, scientific articles, and scholarly literature.
Provide a research query as input — can be a topic, author name, paper title, or research question.
Results come from academic engines: Google Scholar, arXiv, PubMed, Semantic Scholar, and Crossref.
Each result includes the paper title, snippet/abstract, and a direct source URL.
Use precise academic terminology for best results (e.g. 'transformer attention mechanism NLP' rather than 'how do transformers work').
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$,
$t$Use this tool to search for academic papers, scientific articles, and scholarly literature.
Provide a research query as input — can be a topic, author name, paper title, or research question.
Results come from academic engines: arXiv, PubMed, Semantic Scholar, and Crossref.
Each result includes the paper title, snippet/abstract, the publication date when it is known, and a direct source URL.
Use precise academic terminology for best results (e.g. 'transformer attention mechanism NLP' rather than 'how do transformers work').
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$),
  -- searxng_image_search: description before, description now, instructions before, instructions now
  ('searxng_image_search',
$t$Search for images across Google Images, Bing Images, and DuckDuckGo Images. Returns image URLs, titles, source pages, and thumbnail links.$t$,
$t$Search for images with several image engines at once. Returns image titles, image URLs and source pages.$t$,
$t$Use this tool to find images related to a topic, object, place, or concept.
Provide a descriptive image search query as input.
Results come from image-specific engines: Google Images, Bing Images, and DuckDuckGo Images.
Each result includes the image title, source page URL, and direct image URL when available.
Use descriptive terms for best results (e.g. 'sunset over mountains landscape photography' rather than just 'sunset').
You MUST preserve ALL source URLs and image URLs from the results. Include each URL as an inline Markdown link or image embed. NEVER omit or summarize away the URLs.$t$,
$t$Use this tool to find images related to a topic, object, place, or concept.
Provide a descriptive image search query as input.
Each result includes the image title, source page URL, and direct image URL when available.
Use descriptive terms for best results (e.g. 'sunset over mountains landscape photography' rather than just 'sunset').
You MUST preserve ALL source URLs and image URLs from the results. Include each URL as an inline Markdown link or image embed. NEVER omit or summarize away the URLs.$t$),
  -- searxng_discussion_search: description before, description now, instructions before, instructions now
  ('searxng_discussion_search',
$t$Search community discussions, Q&A threads, and forum posts across Reddit, StackOverflow, and other discussion platforms. Returns thread titles, top answers/comments, and source URLs.$t$,
$t$Search questions and answers about programming on Stack Overflow. Returns titles, snippets, dates when known, and source URLs.$t$,
$t$Use this tool to find community discussions, Q&A answers, and forum threads about a topic.
Provide a question or topic as input — works best with technical questions, opinions, or experience-based queries.
Results come from discussion engines: Reddit and StackOverflow.
Each result includes the thread title, a snippet of the discussion content, and a direct source URL.
This is ideal for questions like 'best practices for X', 'how to fix Y error', 'experiences with Z product', or opinion-based topics.
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$,
$t$Use this tool to find questions and answers about programming, tools and error messages.
Provide a technical question, a topic or an error message as input.
Results come from Stack Overflow only. For opinions, experiences and other forums use a web search instead.
Each result includes the title of the question, a snippet, the date when it is known, and a direct source URL.
This is ideal for questions like 'how to fix Y error' or 'best practices for X in language Y'.
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$)
)
UPDATE public.tools t
SET description = CASE WHEN rtrim(t.description, E' \t\r\n') = rtrim(s.old_description, E' \t\r\n')
                       THEN s.new_description ELSE t.description END,
    instructions = CASE WHEN rtrim(t.instructions, E' \t\r\n') = rtrim(s.old_instructions, E' \t\r\n')
                        THEN s.new_instructions ELSE t.instructions END
FROM shipped s
WHERE t.source_tool = s.source_tool
  AND btrim(COALESCE(t.url, '')) = '';
