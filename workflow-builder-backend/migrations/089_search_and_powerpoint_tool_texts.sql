-- The instructions of the web search, the news search and the PowerPoint tools say what to do when a
-- search is blocked, and that a refused deck is corrected with a short call, as in their files in
-- app/features/tools/instructions. 086 says why a migration does this.
-- One statement, safe to repeat; needs no outer transaction (migrate.sh wraps it in one). The
-- collected schema of deployment/scripts holds no rows, so it has no copy of this.
--
-- Only where it is still the text of 082 (searches) or 086 (PowerPoint), known by its md5, so a text
-- that somebody edited stays. The descriptions did not change.
WITH shipped (source_tool, old_instructions_md5, new_instructions) AS (VALUES
  ('searxng_search', 'b36b655d9e6548204aec6d43acd342ae',
$t$Use this tool for general web search queries. Provide a natural language search query as input.
Returns up to 15 results, each with a title, a snippet, the date of publication when it is known, and a source URL.
Snippets are short and can be cut or out of date. When you have the tool read_web_pages, read the best links with it before you answer.
For current topics set time_range to day, week, month or year, so that old pages are left out. Without results, try again with a longer time or without it.
A last line names engines that did not answer. When a search answers that it is blocked, do not use it again, also not in other words: go on with searxng_news_search, if you have it, and with the pages and results that you have. Tell the user what could not be looked up, not that there is nothing to find.
For academic/scientific searches, prefer the SearxNG Academic Search tool instead.
For recent news, prefer the SearxNG News Search tool instead.
For image lookups, prefer the SearxNG Image Search tool instead.
For community discussions and Q&A, prefer the SearxNG Discussion Search tool instead.
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$),
  ('searxng_news_search', '905910f1a5be4fdf8b1db85f13d5764a',
$t$Use this tool to search for recent news articles and current events.
Provide a news query as input — can be a topic, event, person, or organization.
Each result includes the headline, a snippet, the publication date or 'date unknown', and a direct source URL. The newest come first.
Snippets are short and can be cut or out of date. When you have the tool read_web_pages, read the best links with it before you answer.
For current topics set time_range to day, week, month or year. Articles without a date are kept, so check their date before you call them recent.
A last line names engines that did not answer. When a search answers that it is blocked, do not use it again, also not in other words: go on with the pages and results that you have, and tell the user what could not be looked up, not that there is no news.
You MUST preserve ALL source URLs from the results. Include each URL as an inline Markdown link [Title](url) next to the relevant information, or list them in a Sources section. NEVER omit or summarize away the URLs.$t$),
  ('powerpoint_toolkit', '250022568474badaef45ffc3c57eff81',
$t$## Which Tool for Which Task

- **A new presentation**: ALWAYS `powerpoint_design_presentation`. You write the plan of all slides in one call, and the program draws a professional deck. Its description says what a plan can hold.
- **A new presentation from the data of a file**: if you have `excel_design_workbook`, first call it ONCE with `source_filename` and all groupings that you need, then design the deck from the totals in its answer, which count as material, and build no trial workbooks.
- **A change to a deck that `powerpoint_design_presentation` made**: first `powerpoint_read_presentation_plan`, then `powerpoint_revise_presentation` with only what changes.
- **A file that the user sent, a template, or a deck that somebody changed by hand**: `powerpoint_inspect_presentation`, then the other tools below.
- At the end give the user the link from `get_powerpoint_download_link`.

## Which Kind of File

- **Word**: text that people read, edit or sign, such as a report, an offer, a letter or minutes.
- **PowerPoint**: something to present.
- **Excel**: numbers to calculate with, and lists to sort and filter.
- **PDF**: a finished piece to send or print that nobody edits, such as a brochure, a flyer, a certificate or a property listing.

Take the kind that the user names. When they name none, take the one that fits, and say in your answer that you can also make another.

## When the Request Is Vague

Ask at most ONE short question, only when its answer would change the whole file, and suggest a default in it, such as "For new clients, about 8 pages?". Otherwise go on with sensible choices for the reader, the goal and the length, and name them in your answer. When you know nothing that the file could say, as for "Make a presentation for my company", that question asks for the facts.

### When a Plan Comes Back

"The deck was not made" or "Nothing was changed" means that no file was written. Correct EVERY line of the list in the way that the answer asks for: often with a short call of `powerpoint_revise_presentation` that holds only the corrections, and not the whole plan again. Do not go over to another tool, and do not give up.
Write only what your material says: the messages of the user, their files and the results of your tools. Do not add causes, effects or forecasts of your own, also not in notes. When you give your own view, say so in the sentence.
In offers and calculations write amounts worked out, such as "11.550 €", not "38.500 € × 30%".
No two figures in a file may contradict each other, such as 38% empty beside 44% occupied, and the numbers of steps stay the same throughout.
When the answer asks you to tell the user something, such as sentences that nobody could check, do it in your final answer.

## Content Formatting Rules (CRITICAL)

PowerPoint is NOT a markdown renderer. All slide text MUST be plain text.

- **NEVER use markdown syntax** like `**bold**`, `*italic*`, `__underline__`, or `# headings` in slide text. The tools handle formatting natively.
- **NEVER prepend bullet characters** like `•`, `·`, `-`, or `*` to bullet items. The tools add bullet formatting automatically.
- **Each bullet string must be plain text only** — no formatting markers of any kind.

## Designed Files (First Choice)

### powerpoint_design_presentation
Makes a whole new deck from a plan of slides.
- Input: `{ filename: string, title: string, language: string, slides: [object], theme?: object }`
- Output: the finished file and what is in it, or a list of all problems and no file.

### powerpoint_read_presentation_plan
Reads the plan of such a deck, with the number of each of its slides. Changes nothing.
- Input: `{ filename: string }`

### powerpoint_revise_presentation
Changes such a deck and draws it again in the same look.
- Input: `{ filename: string, changes: [{ action: string, ... }] }`
- Output: as for powerpoint_design_presentation.

## Other High-Level Tools

### powerpoint_apply_corporate_scaffolding
Wraps an existing presentation with professional structure. Adds a Title slide, Table of Contents (auto-generated from slide titles), and a Thank You/Contact closing slide. Also applies the specified theme.
- Input: `{ filename: string, presentation_title: string, subtitle?: string, author_name?: string, contact_info?: string, theme_name?: string }`
- Use this AFTER creating the content slides to wrap them in corporate structure.
- Output: Confirmation with TOC entries and theme applied.

### powerpoint_add_executive_summary_slide
Adds a professionally formatted executive summary slide with a highlighted Key Takeaways box.
- Input: `{ filename: string, summary_text: string, key_takeaways?: [string], title?: string, insert_at?: int }`
- summary_text: plain text paragraphs (use newlines for paragraph breaks).
- key_takeaways: plain text strings (NO bullet characters). Displayed in a styled callout box.
- insert_at: 0-based slide position (default: append to end).
- Output: Confirmation with takeaway count.

### powerpoint_rebrand_presentation
Rebrand a presentation with a new theme, fonts, colors, and optional logo on every slide.
- Input: `{ filename: string, theme_name: string, logo_path?: string, logo_position?: string, logo_width_inches?: float }`
- theme_name: 'corporate_blue', 'modern_dark', 'pitch_deck', 'minimal_clean'.
- logo_position: 'top_right' (default), 'top_left', 'bottom_right', 'bottom_left'.
- Output: Confirmation with theme and logo status.

### powerpoint_generate_pro_speaker_notes
Auto-generate professional speaker notes for all slides based on their visible content.
- Input: `{ filename: string, style?: string, overwrite_existing?: bool }`
- style: 'talk_track' (default, actionable discussion points), 'key_points' (concise bullets), 'timing_cues' (with timing estimates).
- Output: Confirmation with count of slides updated.

### powerpoint_validate_presentation_integrity
Scan a presentation for professional errors: overlapping shapes, out-of-bounds elements, empty titles, inconsistent fonts, missing notes.
- Input: `{ filename: string }`
- Output: JSON report with severity levels (error/warning/info) and pass/fail summary.

## Available Low-Level Tools

### powerpoint_create_presentation
Creates a new .pptx presentation with slides and content. ALWAYS provide the slides parameter with ALL presentation slides.
- Input: `{ filename: string, slides: [{ layout?: string, title: string, body: string }], title?: string, subtitle?: string, author?: string, subject?: string, dimensions?: string, width_inches?: float, height_inches?: float }`
- slides is REQUIRED. Each entry becomes a slide. Include ALL slides the user wants with their content.
- layout: 'title' (title slide), 'title_content' (heading + body, default), 'section_header', 'title_only', 'blank'.
- body: plain text, use newlines for bullet points. Do NOT use markdown or bullet characters.
- dimensions: 'widescreen' (13.33x7.5, default), 'standard' (10x7.5), or 'custom' (requires width/height).
- Output: Success message with presentation summary.

### powerpoint_add_slide
Adds a new slide with a specific layout.
- Input: `{ filename: string, layout?: string, title?: string, body?: string }`
- layout: 'title', 'title_content', 'section_header', 'two_content', 'comparison', 'title_only', 'blank' (default).
- title/body fill placeholders if the layout has them.
- Output: Confirmation with slide number.

### powerpoint_add_text_box
Adds a text box at a specific position with rich formatting.
- Input: `{ filename: string, slide_index: int, text: string, left?: float, top?: float, width?: float, height?: float, font_name?: string, font_size?: float, font_color?: string, bold?: bool, italic?: bool, alignment?: string, word_wrap?: bool }`
- slide_index is 0-based. Positions/sizes are in inches.
- font_color: hex without '#' (e.g. '333333'). alignment: 'left', 'center', 'right'.
- Newlines in text create separate paragraphs.
- Output: Confirmation with text box details.

### powerpoint_edit_placeholder
Edits an existing placeholder's text and formatting.
- Input: `{ filename: string, slide_index: int, placeholder_index: int, text: string, font_name?: string, font_size?: float, font_color?: string, bold?: bool, italic?: bool, alignment?: string }`
- Use inspect_presentation first to find placeholder indices.
- Output: Confirmation of edit.

### powerpoint_add_image
Inserts an image onto a slide from the shared workdir.
- Input: `{ filename: string, slide_index: int, image_path: string, left?: float, top?: float, width?: float, height?: float }`
- image_path: filename in the shared workdir (e.g. 'logo.png').
- If only width or height is given, aspect ratio is preserved.
- Output: Confirmation with image details.

### powerpoint_add_table
Inserts a table with headers and data rows onto a slide.
- Input: `{ filename: string, slide_index: int, headers: [string], rows?: [[string]], left?: float, top?: float, width?: float, height?: float }`
- Positions/sizes are in inches.
- Output: Summary of table added.

### powerpoint_add_chart
Inserts a chart onto a slide.
- Input: `{ filename: string, slide_index: int, chart_type: string, categories: [string], series: [{ name: string, values: [float] }], title?: string, left?: float, top?: float, width?: float, height?: float }`
- chart_type: 'bar', 'column', 'line', 'pie', 'area', 'scatter', 'doughnut'.
- Output: Summary of chart added.

### powerpoint_add_shape
Adds an auto shape to a slide with optional fill, border, and text.
- Input: `{ filename: string, slide_index: int, shape_type: string, left?: float, top?: float, width?: float, height?: float, fill_color?: string, border_color?: string, border_width?: float, text?: string, font_size?: float, font_color?: string }`
- shape_type: 'rectangle', 'rounded_rectangle', 'oval', 'triangle', 'right_arrow', 'left_arrow', 'up_arrow', 'down_arrow', 'star_5_point', 'star_6_point', 'diamond', 'hexagon', 'chevron', 'pentagon', 'cross', 'heart', 'cloud'.
- Colors are hex without '#'.
- Output: Confirmation of shape added.

### powerpoint_add_connector
Draws a connector line between two shapes on a slide.
- Input: `{ filename: string, slide_index: int, from_shape_index: int, to_shape_index: int, line_color?: string, line_width?: float, arrow_head?: bool, label?: string, label_font_size?: float }`
- Use inspect_presentation to find shape indices. The connector automatically picks the best connection points based on shape positions.
- arrow_head defaults to true (arrowhead at target end).
- label: optional text placed at the connector midpoint (e.g. 'Yes', 'No').
- Output: Confirmation of connector added.

### powerpoint_move_shape
Repositions or resizes an existing shape on a slide.
- Input: `{ filename: string, slide_index: int, shape_index: int, left?: float, top?: float, width?: float, height?: float }`
- Only provided values change; omitted values keep their current value.
- Use inspect_presentation to find shape indices and current positions.
- Output: Confirmation of changes.

### powerpoint_align_shapes
Aligns multiple shapes to a common edge or center line.
- Input: `{ filename: string, slide_index: int, shape_indices: [int], alignment: string }`
- alignment: 'left', 'center_h' (horizontal center), 'right', 'top', 'center_v' (vertical center), 'bottom'.
- At least 2 shape indices required.
- Output: Confirmation of alignment.

### powerpoint_distribute_shapes
Evenly distributes shapes across a horizontal or vertical span.
- Input: `{ filename: string, slide_index: int, shape_indices: [int], direction: string }`
- direction: 'horizontal' or 'vertical'.
- Keeps first and last shapes fixed, redistributes those in between.
- At least 3 shape indices required.
- Output: Confirmation of distribution.

### powerpoint_create_diagram
Creates a flowchart or diagram with automatic layout. PREFERRED tool for flowcharts, data-flow diagrams, and process diagrams.
- Input: `{ filename: string, slide_index: int, nodes: [{id, label, shape?, fill_color?, border_color?, font_color?, font_size?}], edges?: [{from_id, to_id, label?, line_color?}], title?: string, direction?: string, node_width?: float, node_height?: float, spacing_x?: float, spacing_y?: float, margin_top?: float, margin_left?: float }`
- nodes: each needs a unique 'id' and a 'label'. Use 'oval' shape for start/end nodes, 'diamond' for decisions, 'rectangle' for processes.
- edges: connect nodes by id. Use 'label' for branch labels (e.g. 'Yes'/'No' on decision outputs).
- direction: 'top_to_bottom' (default) or 'left_to_right'.
- Auto-computes positions, draws shapes, and adds connector lines with arrowheads.
- Output: Confirmation with node and edge counts.

### powerpoint_generate_process_diagram
Creates a professional process/flow diagram from an ordered list of steps with automatic spacing and connectors.
- Input: `{ filename: string, slide_index: int, steps: [string], title?: string, direction?: string, style?: string, color_scheme?: string }`
- steps: at least 2 step labels. direction: 'horizontal' (default) or 'vertical'.
- style: 'chevron' (default), 'circle', 'rectangle', 'arrow'.
- Output: Confirmation with step count.

### powerpoint_sync_data_to_chart
Inserts a chart from structured data with intelligent type selection.
- Input: `{ filename: string, slide_index: int, data: [{ category_key: value, series1: number, series2: number }], title?: string, chart_type?: string, color_scheme?: string }`
- First key = categories, remaining keys = data series. chart_type: auto-detected or 'bar'/'column'/'line'/'pie'/'area'/'scatter'/'doughnut'.
- Output: Confirmation with chart type and data counts.

### powerpoint_auto_align_and_distribute_elements
Automatically align and distribute all elements on a slide.
- Input: `{ filename: string, slide_index: int, strategy?: string, exclude_title?: bool }`
- strategy: 'grid' (default), 'center_all', 'distribute_horizontal', 'distribute_vertical'.
- Output: Confirmation with aligned shape count.

### powerpoint_set_slide_background
Sets a slide's background to a solid color, gradient, or image.
- Input: `{ filename: string, slide_index: int, color?: string, gradient_color_1?: string, gradient_color_2?: string, image_path?: string }`
- Provide exactly one of: color (solid), gradient pair, or image_path.
- Output: Confirmation of background change.

### powerpoint_add_speaker_notes
Adds or replaces speaker notes on a slide.
- Input: `{ filename: string, slide_index: int, notes: string }`
- Output: Confirmation of notes set.

### powerpoint_duplicate_slide
Duplicates an existing slide (appended to the end).
- Input: `{ filename: string, slide_index: int }`
- Output: Confirmation with new slide index.

### powerpoint_delete_slide
Removes a slide from the presentation.
- Input: `{ filename: string, slide_index: int }`
- Output: Confirmation with remaining slide count.

### powerpoint_move_slide
Reorders a slide from one position to another.
- Input: `{ filename: string, from_index: int, to_index: int }`
- Both indices are 0-based.
- Output: Confirmation of slide move.

### powerpoint_apply_pro_theme
Applies a professional visual theme to the entire presentation.
- Input: `{ filename: string, theme_name: string }`
- Themes: 'corporate_blue' (formal business), 'modern_dark' (tech/modern), 'pitch_deck' (startup/investor), 'minimal_clean' (simple).
- Applies consistent backgrounds, fonts, colors to all slides, tables, and shapes.
- Output: Confirmation of theme applied.

### powerpoint_set_slide_dimensions
Changes the slide dimensions of the presentation.
- Input: `{ filename: string, dimensions: string, width_inches?: float, height_inches?: float }`
- dimensions: 'widescreen' (13.33x7.5), 'standard' (10x7.5), 'custom' (requires width/height).
- Output: Confirmation with new dimensions.

### powerpoint_inspect_presentation
Produces a detailed JSON inspection report.
- Input: `{ filename: string }`
- Output: JSON report with metadata, slides, placeholders, shapes (with positions in inches), tables, charts, images, notes.
- **Always call this after creating or editing a presentation** to verify correctness before delivering to the user.

## Slide Coordinate Reference

- **Widescreen slides**: 13.33 x 7.5 inches. Center point: X=6.67, Y=3.75.
- **Standard slides**: 10.0 x 7.5 inches. Center point: X=5.0, Y=3.75.
- **Safe content area**: Use 0.5in margin on all sides (content from 0.5 to 12.83 on widescreen).
- **Centering a shape**: left = (slide_width - shape_width) / 2. For a 3in shape on widescreen: left = 5.17.
- All positions use **inches** from the top-left corner of the slide.

## Recommended Workflow — Creating a New Presentation

1. **Collect the facts** from the user, their files and your tools.
2. **Design** the whole deck with one call of `powerpoint_design_presentation`.
3. **Correct** every problem that comes back, in the way that the answer asks for.
4. **Link**: share the file with `get_powerpoint_download_link`.
5. **Changes later**: `powerpoint_read_presentation_plan`, then `powerpoint_revise_presentation`, then a new link.

## Recommended Workflow — Creating Diagrams and Flowcharts

1. **Use create_diagram** for flowcharts, process diagrams, and data-flow diagrams. It handles layout and connectors automatically.
2. Provide clear node ids and labels. Use appropriate shapes: 'oval' for start/end, 'diamond' for decisions, 'rectangle' for processes.
3. Define edges with from_id/to_id. Add labels to decision edges (e.g. 'Yes'/'No').
4. **Inspect** the result and use move_shape, align_shapes, or distribute_shapes for fine adjustments.

## Recommended Workflow — Manual Slide-by-Slide (When Needed)

1. **Create** the presentation with `powerpoint_create_presentation` (title, subtitle, dimensions).
2. **Add slides** with `powerpoint_add_slide` choosing appropriate layouts.
3. **Add content** to each slide: text boxes, images, tables, charts, shapes, diagrams.
4. **Add connectors** between shapes with `powerpoint_add_connector` for flow diagrams. Do NOT use text arrows (→, ↓).
5. **Align and distribute** shapes with `powerpoint_align_shapes` and `powerpoint_distribute_shapes` to ensure professional layout.
6. **Add speaker notes** with `powerpoint_add_speaker_notes` for presenter guidance.
7. **Theme** the presentation with `powerpoint_apply_pro_theme` for professional appearance.
8. **Inspect** with `powerpoint_inspect_presentation` to validate correctness.
9. **Download** link via `get_powerpoint_download_link` to share the file.

## Recommended Workflow — Editing an Existing Presentation

1. **Inspect FIRST** — ALWAYS call `powerpoint_inspect_presentation` before making changes to understand slide structure, placeholders, and content.
2. **Edit placeholders** with `powerpoint_edit_placeholder` for existing text.
3. **Add new content** using add_text_box, add_image, add_table, add_chart, add_shape, create_diagram.
4. **Fix alignment** with move_shape, align_shapes, distribute_shapes after adding elements.
5. **Manage slides** with duplicate_slide, delete_slide, move_slide as needed.
6. **Inspect again** after edits to verify correctness.
7. **Download** link to share the updated file.

## Best Practices

- ALWAYS use plain text for slide content. NEVER use markdown formatting or bullet characters.
- Make new presentations with `powerpoint_design_presentation`. The advice below is for files that it did not make.
- Use `powerpoint_apply_corporate_scaffolding` to add Title, TOC, and Thank You slides automatically.
- Use descriptive filenames like 'q4_sales_deck.pptx' not 'output.pptx'.
- Apply themes AFTER all content is added (themes style existing content).
- Always run inspect_presentation before delivering to catch issues.
- Use consistent layouts across slides for professional appearance.
- **For flowcharts/diagrams**: Always use `create_diagram` instead of manually placing shapes and text arrows.
- **For connecting shapes**: Use `add_connector` to draw real connector lines. NEVER use text characters (→, ↓, ←, ↑) as arrows.
- **For alignment**: After placing shapes manually, use `align_shapes` (center_h for vertical flows, center_v for horizontal flows) and `distribute_shapes` to ensure even spacing.
- Position elements carefully using left/top/width/height to avoid overlaps.
- For data-heavy slides, prefer charts over tables when possible.
- Use the 'pitch_deck' theme for investor/startup presentations.
- Use the 'corporate_blue' theme for formal business presentations.
- Add speaker notes to every slide for presentation guidance.$t$)
)
UPDATE public.tools t
SET instructions = s.new_instructions
FROM shipped s
WHERE t.source_tool = s.source_tool
  AND btrim(COALESCE(t.url, '')) = ''
  AND md5(rtrim(t.instructions, E' \t\r\n')) = s.old_instructions_md5;
