-- Bring the built-in file tools in the database up to date with their files in
-- app/features/tools/instructions, as 082 did for the search tools: the seeder never
-- changes a tool that exists, and agents are given the stored instructions.
-- One statement, safe to repeat; needs no outer transaction (migrate.sh wraps it in
-- one). The collected schema of deployment/scripts holds no rows, so it has no copy
-- of this: apply this file by hand to a hosted database that has these tools.
--
-- People can edit these texts in the app. Description and instructions are replaced
-- one by one, each only where it is still the text that was shipped before (there
-- was one, since the first commit), known by its md5. Spaces and line breaks at its
-- end do not count.
-- Only rows without an address are built-in; the others are servers of somebody.
--
-- More tools can be added until this is released: tests/migrations/086_fixture.py
-- prints the rows between the two marks. After that they need a new migration.
WITH shipped (source_tool, old_description_md5, old_instructions_md5, new_description, new_instructions) AS (VALUES
  -- rows begin
  ('powerpoint_toolkit', '3368e1899b459b7b9722145443426b81', 'bf7b4f9f4f6a6fdada183a025b29a8cd',
$t$Design professional PowerPoint presentations (.pptx) from a plan of slides, change them later, and edit, style, and inspect existing files. Supports slides with multiple layouts, text boxes, images, tables, charts, shapes, connectors, diagrams, speaker notes, backgrounds, professional themes, slide management, and detailed inspection reports.$t$,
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

"The deck was not made" or "Nothing was changed" means that no file was written. Correct EVERY line of the list and make the whole call again. Do not go over to another tool, and do not give up.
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
3. **Correct** every problem that comes back and call it again with the whole plan.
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
- Add speaker notes to every slide for presentation guidance.$t$),
  ('word_toolkit', 'aaeb71157df1e0dc5e9cccefa247a297', '14c0f7ae07156133b558df5971055641',
$t$Design professional Word documents (.docx) from a plan of parts, change them later, and structure, edit, and check existing files. Supports template-based creation, structured reports from JSON data, executive summaries, legal disclaimers, table of contents, formatted tables with smart pagination, accessibility validation, tracked changes, comment extraction, smart layout, and placeholder replacement.$t$,
$t$## Which Tool for Which Task

- **A new document**: ALWAYS `word_design_document`. You write the plan of all parts in one call, and the program draws a professional document. Its description says what a plan can hold.
- **A new document from the data of a file**: if you have `excel_design_workbook`, first call it ONCE with `source_filename` and all groupings that you need, then design the document from the totals in its answer, which count as material, and build no trial workbooks.
- **A change to a document that `word_design_document` made**: first `word_read_document_plan`, then `word_revise_document` with only what changes.
- **A file that the user sent, a template, or a document that somebody changed by hand**: `word_summarize_structure_for_agent`, then the other tools below. A template with placeholders: `word_create_document_from_template`.
- At the end give the user the link from `get_document_download_link`.

## Which Kind of File

- **Word**: text that people read, edit or sign, such as a report, an offer, a letter or minutes.
- **PowerPoint**: something to present.
- **Excel**: numbers to calculate with, and lists to sort and filter.
- **PDF**: a finished piece to send or print that nobody edits, such as a brochure, a flyer, a certificate or a property listing.

Take the kind that the user names. When they name none, take the one that fits, and say in your answer that you can also make another.

## When the Request Is Vague

Ask at most ONE short question, only when its answer would change the whole file, and suggest a default in it, such as "For new clients, about 8 pages?". Otherwise go on with sensible choices for the reader, the goal and the length, and name them in your answer. When you know nothing that the file could say, as for "Make a presentation for my company", that question asks for the facts.

### When a Plan Comes Back

"The document was not made" or "Nothing was changed" means that no file was written. Correct EVERY line of the list and make the whole call again. Do not go over to another tool, and do not give up.
Write only what your material says: the messages of the user, their files and the results of your tools. Do not add causes, effects or forecasts of your own, also not in notes. When you give your own view, say so in the sentence.
In offers and calculations write amounts worked out, such as "11.550 €", not "38.500 € × 30%".
No two figures in a file may contradict each other, such as 38% empty beside 44% occupied, and the numbers of steps stay the same throughout.
When the answer asks you to tell the user something, such as sentences that nobody could check, do it in your final answer.

## Designed Files (First Choice)

### word_design_document
Makes a whole new document from a plan of parts.
- Input: `{ filename: string, title: string, language: string, parts: [object], theme?: object, page_size?: 'A4' | 'Letter' }`
- Output: the finished file and what is in it, or a list of all problems and no file.

### word_read_document_plan
Reads the plan of such a document, with the number of each of its parts. Changes nothing.
- Input: `{ filename: string }`

### word_revise_document
Changes such a document and draws it again in the same look.
- Input: `{ filename: string, changes: [{ action: string, ... }] }`
- Output: as for word_design_document.

## Tools for Files That Exist

### word_create_document_from_template
Creates a document from a .docx/.dotx template with optional placeholder replacement.
- Input: `{ filename: string, template_path: string, placeholders?: { key: value }, title?: string, author?: string, subject?: string }`
- Copies the template, sets metadata, and replaces {{KEY}} tags throughout the document.
- Keys in placeholders are auto-wrapped in {{ }} if not already present.
- Output: Success message with replacement count.

### word_generate_executive_summary
Adds an executive summary section with a highlighted call-out box for key takeaways.
- Input: `{ filename: string, summary_text: string, key_takeaways?: [string], heading_text?: string }`
- summary_text: The body text. Newlines create multiple paragraphs.
- key_takeaways: Bullet points in a blue shaded call-out box.
- Output: Confirmation of summary added.

### word_add_standard_legal_disclaimer
Appends mandatory legal/compliance text to the document in a distinctive style.
- Input: `{ filename: string, disclaimer_text: string, style?: string, include_date?: bool }`
- style: 'full' (page break + dedicated page, default) or 'compact' (inline).
- include_date: Appends current date (default true).
- Output: Confirmation of disclaimer added.

### word_sync_structured_report
Generates a complete report section from JSON data: heading + intro paragraph + formatted table.
- Input: `{ filename: string, section_heading: string, data: [{ key: value }], introduction_text?: string, table_style?: string, heading_level?: int }`
- data: List of dicts. Dict keys become column headers automatically.
- Output: Summary with row/column counts.

### word_insert_formatted_bi_table
Inserts a professionally formatted table with alternating row colors, bold headers, and smart pagination.
- Input: `{ filename: string, headers: [string], rows?: [[string]], title?: string, theme_name?: string }`
- theme_name: 'corporate_blue', 'modern_dark', 'legal_brief', 'minimal_clean' for header/row colors.
- Smart pagination (keepWithNext) prevents tables from splitting across pages.
- Output: Summary of formatted table added.

### word_auto_generate_table_of_contents
Inserts a native Word TOC field that auto-populates when opened in Word/LibreOffice.
- Input: `{ filename: string, title?: string, max_level?: int }`
- max_level: Maximum heading level to include (1-9, default 3).
- Output: Confirmation with note about field update requirement.

### word_apply_tracked_changes_review
Enables or disables tracked changes (redline) protection for review workflows.
- Input: `{ filename: string, author_name?: string, enable?: bool }`
- When enabled, all edits are recorded as revisions for human approval.
- Output: Confirmation of protection state change.

### word_validate_document_accessibility
Checks for accessibility issues: missing alt-text, heading hierarchy violations, small fonts.
- Input: `{ filename: string }`
- Output: JSON report with errors, warnings, and passed checks.
- **Run this before delivering any document** to ensure accessibility compliance.

### word_extract_and_resolve_comments
Extracts all margin comments from a document as structured JSON.
- Input: `{ filename: string }`
- Output: JSON with comment count, author, date, and text for each comment.
- Use the extracted comments to apply requested changes programmatically.

### word_apply_smart_layout
Applies professional page layout: page size, margins, and line spacing.
- Input: `{ filename: string, page_size?: string, margin_preset?: string, line_spacing?: float }`
- page_size: 'A4' (default) or 'letter'.
- margin_preset: 'normal' (default), 'narrow', or 'wide'.
- Output: Summary of layout changes.

### word_batch_replace_placeholders
Replaces {{TAGS}} across the entire document (body, headers, footers, tables) in a single pass.
- Input: `{ filename: string, replacements: { key: value } }`
- Keys are auto-wrapped in {{ }} if not already present.
- Output: Count of replacements per placeholder.

### word_find_and_replace_text
Replaces **plain text** everywhere (body, table cells, headers, footers)—not only {{placeholders}}.
- Input: `{ filename: string, find_text: string, replace_text: string, match_case?: bool }`
- Use when the template shows literal boilerplate like `Title` instead of `{{PROGRAM_TITLE}}`.
- Example: replace `Title` with the programme name from the source document.
- Output: Replacement count or a message if nothing matched.

### word_summarize_structure_for_agent
Produces a compact text summary of the document structure (heading outline, counts, tables).
- Input: `{ filename: string }`
- Output: Minimal-token text summary (not JSON). Use for self-inspection before delivery.
- **Always call this after creating or editing a document** to verify correctness.

### word_add_sections
Inserts one or more heading+content sections into an EXISTING document at a specified position.
- Input: `{ filename: string, sections: [{ heading: string, heading_level?: int, content: string }], position?: string }`
- sections: Each becomes a heading + body paragraphs.
- position: 'end' (default, append), 'start' (prepend), 'before:<Heading Text>' (insert before that heading), 'after:<Heading Text>' (insert after that heading's section).
- **Use this tool when you need to ADD content to an existing document. Do NOT make a new document for this.**
- Output: Confirmation with section count and paragraph total.

### word_replace_section_content
Replaces the body content under an existing heading. The heading is preserved; only body paragraphs are swapped.
- Input: `{ filename: string, heading_text: string, new_content: string, match_mode?: string }`
- heading_text: The heading to find in the document.
- new_content: Replacement text. Newlines create separate paragraphs.
- match_mode: 'exact' (default) or 'contains' for partial heading match.
- **Use this tool when you need to UPDATE or FILL IN content under an existing heading.**
- Output: Confirmation with removed/added paragraph counts.

### word_delete_section
Removes a section (heading + all its body content) from the document.
- Input: `{ filename: string, heading_text: string, match_mode?: string, include_subsections?: bool }`
- heading_text: The heading to find and delete.
- match_mode: 'exact' (default) or 'contains'.
- include_subsections: If true (default), also removes nested sub-headings and their content.
- Output: Confirmation with count of removed elements.

## Recommended Workflow — Creating a New Document

1. **Collect the facts** from the user, their files and your tools.
2. **Design** the whole document with one call of `word_design_document`.
3. **Correct** every problem that comes back and call it again with the whole plan.
4. **Link**: share the file with `get_document_download_link`.
5. **Changes later**: `word_read_document_plan`, then `word_revise_document`, then a new link.

## Recommended Workflow — Editing an Existing Document

**IMPORTANT: When the user asks to fill, update, or edit an existing document, use `word_add_sections` or `word_replace_section_content`. Do NOT create a new document.**

1. **Summarize FIRST** — call `word_summarize_structure_for_agent` to understand the document structure.
2. **Extract comments** — if the document has review comments, use `word_extract_and_resolve_comments` to read them.
3. **Edit content** — use `word_replace_section_content` to update existing sections, `word_add_sections` to insert new sections, or `word_delete_section` to remove unwanted sections.
4. **Structured data** — use `word_sync_structured_report` or `word_insert_formatted_bi_table` to add tables/reports.
5. **Enable review** — use `word_apply_tracked_changes_review` if changes need human approval.
6. **Validate** — run `word_validate_document_accessibility` before delivery.
7. **Summarize** — verify with `word_summarize_structure_for_agent`.
8. **Download** link to share the updated file.

## Best Practices

- Make new documents with `word_design_document`. The advice below is for files that it did not make.
- **NEVER use `word_design_document` to edit an existing file.** Use `word_add_sections` or `word_replace_section_content` instead.
- When asked to 'fill' or 'update' a document, always use the editing tools (`add_sections`, `replace_section_content`) on the existing file.
- Use descriptive filenames like 'q4_board_report.docx' not 'output.docx'.
- For template-based workflows, use `create_document_from_template` with placeholders instead of creating from scratch.
- Use `sync_structured_report` when you have JSON/dict data — it handles heading, intro, and table creation in one call.
- Use `insert_formatted_bi_table` instead of raw table creation — it adds alternating rows, bold headers, and prevents page splits. It falls back automatically if the template omits the default ``Table Grid`` style.
- Apply layout AFTER all content is added (layout adjusts margins and spacing for existing content).
- Always run `validate_document_accessibility` before delivering to catch alt-text and heading issues.
- Always run `summarize_structure_for_agent` as the final check before sharing with the user.
- For legal/compliance documents, always include `add_standard_legal_disclaimer`.
- Use heading levels consistently (H1 for main sections, H2 for subsections).$t$),
  ('excel_toolkit', 'b2d4963331ff07f19fb6d6021d39090c', '8280daa4a95b09da254c0a2d414bfcee',
$t$Design professional Excel workbooks (.xlsx) with live formulas and charts from a plan of sheets, change them later, and analyze, format, and validate existing files. Specify WHAT you want (column names, operations, business goals) — Python handles all coordinate math, formula construction, and range detection.$t$,
$t$## Which Tool for Which Task

- **A new workbook**: ALWAYS `excel_design_workbook`. You write the plan of all sheets in one call, and the program draws a professional workbook. Its description says what a plan can hold.
- **A change to a workbook that `excel_design_workbook` made**: first `excel_read_workbook_plan`, then `excel_revise_workbook` with only what changes.
- **A new workbook from the data of a file that the user sent**: `excel_design_workbook` with the name of their .xlsx or .csv as `source_filename` of a table. Do not copy its rows. `excel_summarize_structure_for_agent` tells the columns of an .xlsx.
- **A file that the user sent and wants changed, a template, or a workbook that somebody changed by hand**: `excel_summarize_structure_for_agent`, then the other tools below.
- At the end give the user the link from `get_excel_download_link`.
- A number in a text that comes from the workbook is a formula in braces, such as "Rent takes {rent / total} of all.", so it is always right.

## Which Kind of File

- **Word**: text that people read, edit or sign, such as a report, an offer, a letter or minutes.
- **PowerPoint**: something to present.
- **Excel**: numbers to calculate with, and lists to sort and filter.
- **PDF**: a finished piece to send or print that nobody edits, such as a brochure, a flyer, a certificate or a property listing.

Take the kind that the user names. When they name none, take the one that fits, and say in your answer that you can also make another.

## When the Request Is Vague

Ask at most ONE short question, only when its answer would change the whole file, and suggest a default in it, such as "For new clients, about 8 pages?". Otherwise go on with sensible choices for the reader, the goal and the length, and name them in your answer. When you know nothing that the file could say, as for "Make a presentation for my company", that question asks for the facts.

### When a Plan Comes Back

"The workbook was not made" or "Nothing was changed" means that no file was written. Correct EVERY line of the list and make the whole call again. Do not go over to another tool, and do not give up.
Write only what your material says: the messages of the user, their files and the results of your tools. Do not add causes, effects or forecasts of your own, also not in notes. When you give your own view, say so in the sentence.
No two figures in a file may contradict each other, such as 38% empty beside 44% occupied, and the numbers of steps stay the same throughout.
When the answer asks you to tell the user something, such as sentences that nobody could check, do it in your final answer.

## Designed Files (First Choice)

### excel_design_workbook
Makes a whole new workbook from a plan of sheets.
- Input: `{ filename: string, title: string, language: string, sheets: [object], theme?: object }`
- Output: the finished file and what is in it, or a list of all problems and no file.

### excel_read_workbook_plan
Reads the plan of such a workbook, with the number of each of its sheets. Changes nothing.
- Input: `{ filename: string }`

### excel_revise_workbook
Changes such a workbook and draws it again in the same look.
- Input: `{ filename: string, changes: [{ action: string, ... }] }`
- Output: as for excel_design_workbook.

## Intent-Based Tools for Files That Exist

These tools accept column NAMES and business GOALS — never cell coordinates.
Python handles all range detection, formula construction, and coordinate math.

### excel_sync_data_table
Replaces or appends a full dataset to a named sheet. Creates the file/sheet if needed.
- Input: `{ filename: string, sheet_name: string, data: [{ col: value }], mode?: 'replace'|'append' }`
- Use 'replace' (default) to overwrite existing data; 'append' to add rows below.
- Column mapping uses fuzzy matching — exact header spelling is not required.

### excel_convert_to_excel_table
Wraps a sheet's data in an official Excel Table (ListObject) for structured references and auto-filters.
- Input: `{ filename: string, sheet_name: string, table_name?: string }`

### excel_deduplicate_records
Removes duplicate rows based on key columns.
- Input: `{ filename: string, sheet_name: string, key_columns: [string], keep?: 'first'|'last' }`
- key_columns are fuzzy-matched; use compound keys like ['OrderID', 'SKU'] for composite uniqueness.

### excel_add_column_aggregation
Adds a formula (SUM, AVERAGE, COUNT, MIN, MAX, MEDIAN) below a named column.
- Input: `{ filename: string, sheet_name: string, column_name: string, operation: string, label?: string }`
- column_name is fuzzy-matched. The formula is written in the row below the last data row.
- operation: 'sum', 'mean', 'count', 'min', 'max', or 'median'.

### excel_map_related_data
Brings a column from one sheet into another by joining on a shared key — no VLOOKUP coordinates needed.
- Input: `{ filename: string, source_sheet: string, target_sheet: string, join_key: string, source_column: string, target_column_name?: string }`
- Example: 'Bring the Price from Products into Orders based on SKU'.
- Writes IFERROR-wrapped VLOOKUP formulas automatically.

### excel_generate_period_comparison
Creates a comparison column between two numeric columns (growth, variance, ratio).
- Input: `{ filename: string, sheet_name: string, column_a: string, column_b: string, output_column_name?: string, method?: string }`
- method: 'pct_change' (default, formatted as %), 'difference' (B-A), or 'ratio' (B/A).

### excel_create_pivot_table
Creates a pivot table from source data and writes it to a new sheet.
- Input: `{ filename: string, source_sheet: string, target_sheet: string, rows: [string], values: string, columns?: [string], agg_func?: string }`
- agg_func: 'sum' (default), 'mean', 'count', 'min', or 'max'.

### excel_apply_corporate_branding
Applies a professional theme with optional company header and disclaimer footer.
- Input: `{ filename: string, theme_name: string, company_name?: string, disclaimer_text?: string, sheet_name?: string }`
- Themes: corporate_blue (formal), modern_dark (dashboards), financial_report (accounting), minimal_clean (simple).
- Adds header styling, alternating rows, auto-fit columns, frozen headers, print setup, and optional branding.

### excel_auto_format_column_types
Scans column headers and content, then applies appropriate number formats automatically.
- Input: `{ filename: string, sheet_name?: string }`
- Detects: currency columns (Price, Cost, Revenue → #,##0.00), percentage columns (Rate, % → 0.00%), date columns → YYYY-MM-DD.

### excel_protect_formulas_and_headers
Locks header row and formula cells, leaving data-entry cells editable. Essential for production workbooks.
- Input: `{ filename: string, sheet_name?: string, password?: string }`

### excel_validate_workbook_integrity
Checks for #REF!, #VALUE!, #N/A, #NAME?, #DIV/0! errors, empty columns, and duplicate headers.
- Input: `{ filename: string, sheet_name?: string }`
- Returns a human-readable report. ALWAYS call this before delivering a workbook.

### excel_summarize_structure_for_agent
Returns a compact text summary of workbook structure: sheet names, column headers, types, row counts.
- Input: `{ filename: string, sheet_name?: string }`
- Use this FIRST when working with an existing or uploaded file to understand its layout.
- Minimizes token usage compared to full inspection.

## Using Formulas in Data

Any string value starting with '=' that `excel_sync_data_table` writes is kept as a live Excel formula.

**CRITICAL:** Whenever a row's value can be derived from other rows (subtotals, totals, differences, ratios, margins, etc.),
you MUST pass an Excel formula (e.g. `"=B2-B3"`, `"=SUM(B2:B5)"`) instead of computing and hardcoding the number.
This applies to ALL domains — financial statements, budgets, inventories, timesheets, scorecards, etc.
Formulas make the spreadsheet dynamic so changes to source values propagate automatically.

Row 1 is always headers, row 2 is the first data row. `excel_summarize_structure_for_agent` tells the row counts.

## Recommended Workflow — Creating a New Workbook

1. **Collect the facts** from the user, their files and your tools.
2. **Design** the whole workbook with one call of `excel_design_workbook`.
3. **Correct** every problem that comes back and call it again with the whole plan.
4. **Link**: share the file with `get_excel_download_link`.
5. **Changes later**: `excel_read_workbook_plan`, then `excel_revise_workbook`, then a new link.

## Recommended Workflow — Editing an Uploaded File

1. **Summarize FIRST** — ALWAYS call `excel_summarize_structure_for_agent` before changes.
2. **Sync** updated data with `excel_sync_data_table` if replacing or appending rows.
3. **Deduplicate** with `excel_deduplicate_records` if data has duplicates.
4. **Aggregate**, **Map**, **Compare**, **Pivot** as needed.
5. **Brand** and **Auto-format** for presentation.
6. **Protect** formulas for safe distribution.
7. **Validate** after all edits to catch issues.
8. **Download** link via `get_excel_download_link`.

## Best Practices

- Use descriptive filenames like 'q4_sales_report.xlsx'.
- Make new workbooks with `excel_design_workbook`. The advice below is for files that it did not make.
- Always summarize structure first when working with uploaded files.
- Apply branding AFTER all data editing is complete.
- Always validate before delivering to catch errors and empty columns.
- For financial data, use the 'financial_report' theme.
- **Always use Excel formulas for derived/calculated values** — never hardcode totals, subtotals, or any value computable from other cells.
- Use `excel_convert_to_excel_table` for data that will be referenced in formulas — structured references are more readable and less error-prone.
- Protect formulas before sharing with end users to prevent accidental overwrites.$t$),
  ('pdf_toolkit', 'b8b2bd63991d5c648e3e0a3de6eda22a', '9edfe54445767279793cb7cef89fb2da',
$t$Design professional PDFs, such as brochures, flyers, reports and certificates, from a plan of pages, change them later, and convert existing Office documents (.docx, .pptx) to PDF.$t$,
$t$## Which Tool for Which Task

- **A new PDF**: ALWAYS `pdf_design_pdf`. You write the plan of all pages in one call, and the program draws a professional PDF. Its description says what a plan can hold.
- **A new PDF from the data of a file**: if you have `excel_design_workbook`, first call it ONCE with `source_filename` and all groupings that you need, then design the PDF from the totals in its answer, which count as material, and build no trial workbooks.
- **A change to a PDF that `pdf_design_pdf` made**: first `pdf_read_pdf_plan`, then `pdf_revise_pdf` with only what changes.
- **A .docx or .pptx file that exists and is wanted as a PDF**: `pdf_convert_file_to_pdf` or `pdf_convert_url_to_pdf`. Do not make a Word or PowerPoint file only to convert it.
- At the end give the user the link from `get_pdf_download_link`.

## Which Kind of File

- **Word**: text that people read, edit or sign, such as a report, an offer, a letter or minutes.
- **PowerPoint**: something to present.
- **Excel**: numbers to calculate with, and lists to sort and filter.
- **PDF**: a finished piece to send or print that nobody edits, such as a brochure, a flyer, a certificate or a property listing.

Take the kind that the user names. When they name none, take the one that fits, and say in your answer that you can also make another.

## When the Request Is Vague

Ask at most ONE short question, only when its answer would change the whole file, and suggest a default in it, such as "For new clients, about 8 pages?". Otherwise go on with sensible choices for the reader, the goal and the length, and name them in your answer. When you know nothing that the file could say, as for "Make a presentation for my company", that question asks for the facts.

### When a Plan Comes Back

"The PDF was not made" or "Nothing was changed" means that no file was written. Correct EVERY line of the list and make the whole call again. Do not go over to another tool, and do not give up.
Write only what your material says: the messages of the user, their files and the results of your tools. Do not add causes, effects or forecasts of your own, also not in notes. When you give your own view, say so in the sentence.
In offers and calculations write amounts worked out, such as "11.550 €", not "38.500 € × 30%".
No two figures in a file may contradict each other, such as 38% empty beside 44% occupied, and the numbers of steps stay the same throughout.
When the answer asks you to tell the user something, such as sentences that nobody could check, do it in your final answer.

## Designed Files (First Choice)

### pdf_design_pdf
Makes a whole new PDF from a plan of pages.
- Input: `{ filename: string, title: string, language: string, pages: [object], format?: 'brochure' | 'flyer' | 'report', paper?: string, theme?: object }`
- Output: the finished file and what is in it, or a list of all problems and no file.

### pdf_read_pdf_plan
Reads the plan of such a PDF, with the number of each of its pages. Changes nothing.
- Input: `{ filename: string }`

### pdf_revise_pdf
Changes such a PDF and draws it again in the same look.
- Input: `{ filename: string, changes: [{ action: string, ... }] }`
- Output: as for pdf_design_pdf.

## Tools That Convert a File

### pdf_convert_file_to_pdf
Converts a .docx or .pptx file already on the shared volume to PDF.
- Input: `{ filename: string }`
- The file must exist in the shared workdir (e.g. created by Word or PowerPoint tools).
- Output PDF is saved to the same workdir with a .pdf extension (e.g. 'report.docx' becomes 'report.pdf').
- Output: Success message with the PDF filename and size.

### pdf_convert_url_to_pdf
Downloads a remote .docx or .pptx file and converts it to PDF.
- Input: `{ url: string, output_filename?: string }`
- The URL must point directly to a .docx or .pptx file (max 50 MB).
- output_filename: Optional desired PDF name (must end in .pdf). If omitted, derived from the URL.
- Output: Success message with the PDF filename and size.

## Converting from a URL

1. Call `pdf_convert_url_to_pdf` with the document URL.
2. The file is downloaded, converted, and the PDF is saved to the shared volume.
3. Share the PDF via a download-link tool.

## Recommended Workflow — Creating a New PDF

1. **Collect the facts** from the user, their files and your tools.
2. **Design** the whole PDF with one call of `pdf_design_pdf`.
3. **Correct** every problem that comes back and call it again with the whole plan.
4. **Link**: share the file with `get_pdf_download_link`.
5. **Changes later**: `pdf_read_pdf_plan`, then `pdf_revise_pdf`, then a new link.

## Recommended Workflow — Converting a File That Exists

1. **Convert** it with `pdf_convert_file_to_pdf`.
2. **Share the PDF** with `get_pdf_download_link`.

## Best Practices

- Always verify the source document exists (e.g. via inspect tools) before converting.
- For documents created with Word or PowerPoint tools, apply themes and finalize content before converting to PDF.
- Use descriptive output filenames like 'q4_report.pdf' rather than generic names.
- The converter preserves all formatting, images, charts, and layout from the source document.$t$)
  -- rows end
)
UPDATE public.tools t
SET description = CASE WHEN md5(rtrim(t.description, E' \t\r\n')) = s.old_description_md5
                       THEN s.new_description ELSE t.description END,
    instructions = CASE WHEN md5(rtrim(t.instructions, E' \t\r\n')) = s.old_instructions_md5
                        THEN s.new_instructions ELSE t.instructions END
FROM shipped s
WHERE t.source_tool = s.source_tool
  AND btrim(COALESCE(t.url, '')) = '';
