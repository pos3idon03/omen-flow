-- The instructions of the built-in PDF tools no longer name convert_url_to_pdf, which is gone as it
-- fetched any address, as in app/features/tools/instructions/pdf_toolkit.json. 086 says why a migration
-- does this. One statement, safe to repeat; needs no outer transaction (migrate.sh wraps it in one).
-- The collected schema of deployment/scripts holds no rows, so it has no copy of this.
--
-- Only where it is still the text of 086, known by its md5, so a text that somebody edited stays.
UPDATE public.tools
SET instructions = $t$## Which Tool for Which Task

- **A new PDF**: ALWAYS `pdf_design_pdf`. You write the plan of all pages in one call, and the program draws a professional PDF. Its description says what a plan can hold.
- **A new PDF from the data of a file**: if you have `excel_design_workbook`, first call it ONCE with `source_filename` and all groupings that you need, then design the PDF from the totals in its answer, which count as material, and build no trial workbooks.
- **A change to a PDF that `pdf_design_pdf` made**: first `pdf_read_pdf_plan`, then `pdf_revise_pdf` with only what changes.
- **A .docx or .pptx file that exists and is wanted as a PDF**: `pdf_convert_file_to_pdf`. Do not make a Word or PowerPoint file only to convert it.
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
- The converter preserves all formatting, images, charts, and layout from the source document.$t$
WHERE source_tool = 'pdf_toolkit'
  AND btrim(COALESCE(url, '')) = ''
  AND md5(rtrim(instructions, E' \t\r\n')) = 'adb57e50ade13d1a72bed7f4a246b7cc';
