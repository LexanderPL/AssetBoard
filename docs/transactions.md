# Transactions

Expenses and income are entered on the Transactions page ("Transactions" in the main navigation,
or an address such as `/transactions/2026-10`; `/transactions` opens the current month). It has
the same month navigation as the [month page](months.md) (Previous, Next, Today and the month
picker); "Month" in the main navigation opens that month's summary (on another page it opens
the current month). The page is only for entries: the flow bar and planned values are on the month page. The page has two tables,
**Expenses** and **Income**, with one row per entry, ordered by date and then by the order you
entered them. Add entries in the final row of the relevant table. The heading is **Transactions**
with the viewed month as its subtitle. Use the separate category filter below the month controls
to narrow the ledger or select **All categories** to clear it.

On a phone (below the `sm` breakpoint) each entry is a square stacked row instead of a wide
table: the full localized date and amount come first, then the description and category with
archived labels and badges, then the row actions. Long descriptions, category names and other
localized values wrap instead of being clipped or truncated, and **Edit**/**Delete** (or the
pending **Confirm**/**Skip** and skipped **Undo** actions) stay visible without sideways
scrolling. The header actions and row actions keep 44 px touch targets. From `sm` up the
spreadsheet table is unchanged; History and Reports keep their horizontal scroll region.

Screenshots: [desktop light](assets/screenshots/desktop/light/transactions.jpg) ·
[desktop dark](assets/screenshots/desktop/dark/transactions.jpg) ·
[phone light](assets/screenshots/phone/light/transactions.jpg) ·
[phone dark](assets/screenshots/phone/dark/transactions.jpg). See the
[gallery](screenshots.md#transactions).

Every entry has a date, an amount, an optional description and a category. Amounts are in the
workspace's base currency (Workspace settings); once an entry exists, the base currency can no
longer be changed.

## Adding entries

Editors and owners see an empty **entry row** at the bottom of each table, ending in an **Add**
button that fills its cell. Type into it the way you would type into a spreadsheet:

1. **Day**: the day of the month you are looking at (`7`), or a full date (`2026-10-07` or
   `07.10.2026`). A full date in another month is saved to that month; the page says so and
   links to it.
2. **Amount**: as you write it in your language, for example `12.50`, `12,5`, `1,234.56` or
   `1 234,56`. It must be greater than zero, with no more decimal places than the currency has.
3. **Description** (optional, up to 200 characters).
4. **Category**: only the active categories of the table's kind are offered (expense categories
   in the Expenses table, income categories in the Income table), under the heading "Expense
   categories" or "Income categories". As everywhere in the app, such a heading only groups the
   list and cannot be chosen.

An entry dated after today is not posted yet: the button reads **Plan**, and saving creates a
one-time recurring item with one pending occurrence (see [Recurring items](recurring.md)). A
planned entry needs a description, because the recurring item is named by it. Editing a saved
entry to a future date does the same: the entry becomes that same one-time plan for its new
date, so it leaves the posted rows (Actual) and shows as pending (Expected) in that month. It
appears in the month summary's Actual column as "+ … pending" until it is confirmed; its day-of-month is shown like a posted entry. **Confirm**
opens the date and amount; confirm it there when it happens, or **Cancel** closes the form
without changing anything. **Delete** removes the planned entry and its one-time item. The
expected row of a repeating recurring item or income has **Skip** instead of Delete: the date
stays in the table as a greyed-out **Skipped** row, not counted as pending, with **Undo** to
make it pending again. One-time payments can also be added and edited on the Upcoming payments
page.

An entry recorded from a recurring item (by **Mark paid or received**, or automatically)
cannot be moved to a future date: its date belongs to that occurrence. The edit
is refused with a message; skip the occurrence on the Upcoming page to drop that date, or edit
the recurring schedule to change future dates. Keeping the date today or in the past edits the
row normally.

For now the **date decides whether an entry is planned or actual**: an entry dated today or
earlier is an actual transaction (the payment has happened), one dated after today is a plan
(it has not happened yet). The date is the payment date, not a separate record that the payment
happened; an explicit **Plan**/**Record** choice is a follow-up (see the post-1.0 backlog).

Keys:

- **Tab** moves to the next field (Shift+Tab to the previous one).
- **Enter** saves the row, from any field. The row is ready for the next entry at once: it
  keeps the day (as a day of the month, or the full date you typed if the entry went to another
  month), the other fields are empty, and the cursor is in the Day field with the day selected.
  Type a new day to replace it, or press Tab to keep it. You can go on typing while the entry
  is being saved; nothing you type is lost. Each table keeps its own day.
- **Esc** clears the entry row, the day included.

If something is wrong, nothing is saved: every field with a problem is marked and explained,
and the cursor goes to the first one. The row shows what you had entered for that entry.

A table without any active category of its kind shows a link to the Categories page instead of
an entry row.

## Suggestions

While you type a description, earlier descriptions of the same table that start with what you
typed are listed (most used first; upper and lower case do not matter). Use the arrow keys and
Enter, or click, to pick one: it fills the description and selects the category it was used with
most often. Esc closes the list. Deleted entries and archived categories are never suggested.

Suggestions need JavaScript; without it, type the description and choose the category yourself.

## Editing and deleting

- **Edit** turns the row into fields. Change what you need and press Enter (or **Save**); Esc
  (or **Cancel**) leaves the row unchanged. A row keeps its archived category if it has one,
  but archived categories cannot be chosen anew. Changing the date to another month moves the
  entry there. Changing it to a future date turns the entry into a one-time plan for that date
  (see [Adding entries](#adding-entries)); a description is required then.
- **Delete** removes the entry at once. A message at the bottom of the page offers **Undo** for
  ten seconds and counts them down; after that the deletion stays. Anyone who can edit can undo,
  not only the person who deleted. An entry you are typing in the entry row meanwhile stays
  there. An entry that became a future plan cannot be undone that way: the plan is the entry
  now, and changing its date back to today or earlier posts it again.

## Closed months and viewers

In a closed month (see [Months](months.md)) the tables are read-only for everyone: there is no
entry row and no Edit or Delete. If someone closes the month while you are entering, your entry
is not saved and the page reloads with the closed-month message. A full date in another month
that is closed is refused with a message on the Day field.

Viewers see the tables but no entry row, Edit or Delete.

## Without JavaScript

Every form also works as a plain web form: saving, editing and deleting reload the page. After a
save the entry row keeps the day, as with JavaScript. After a deletion the page offers Undo
while the ten seconds have not passed.

## Showing one category

Clicking a category's name in the month summary opens this page with only that category's
entries (`/transactions/2026-10?category=...`): the other table is hidden, a bar says which
category is shown, and new entries start with that category. **Show all** (or your browser's
Back button) shows everything again. The address includes the category, so the filtered page
can be bookmarked. Choosing a filter (or Show all) reloads the tables, so anything typed but not
yet saved in an entry row is dropped.

## Larger entries stand out

Only genuinely large entries get a background tint: expenses red, income green. Before
anything is tinted, the month needs at least three entries of the same kind (expense or
income) and currency. Their median amount is taken (with an even count, the average of the
two middle amounts), and only entries at or above twice that median are eligible. Eligible
entries then use the same four-step scale, relative to the month's largest entry of that
kind and currency:

| Share of the month's largest | Tint |
| --- | --- |
| under 25% | none |
| 25% to under 50% | lightest |
| 50% to under 75% | light |
| 75% to under 90% | medium |
| 90% and more | strongest |

An entry can clear the median gate and still stay neutral when it is under 25% of the
month's largest amount. One or two entries, or a month of similar amounts, stay neutral; a
clear outlier such as rent or a bonus stands out.

The gate, the median and the largest amount always come from the whole month, in the same
currency, even when only one category is shown. The tint fills the whole row, its Edit and
Delete buttons included; the strongest step is the same colour as a category above plan on
the Month page. The colour is a visual aid only; the amounts say the same. Turn it off under
**Highlight large transactions** on your profile page (see [Your account](accounts.md)).
Saving, deleting or restoring an entry recolours its table.

## History

**History** in the main navigation (`/history`) lists the entries of every month, newest first,
50 per page. Old links to `/transactions?...` with filters, and to the CSV export, lead here.
Type in the **Search…** box above the list to search by description as you type; the list
updates while you type (without JavaScript, press Enter). **Filters** at the top opens the filter
form in a window; click outside it (or press Esc) to close it without changing anything:

- **From** and **To**: dates, both included (`2026-10-07` or `07.10.2026`);
- **Smallest amount** and **Largest amount**: typed as on the Transactions page (`12,5`, `1 234,56`),
  both included;
- **Description contains**: any part of the description; upper and lower case do not matter;
- **Kind**: expenses, income or both;
- **Categories**: tick one or more (archived categories are listed too); none ticked means all.

**Order** sorts by date or by amount. The filters and the search are part of the page address, so
you can bookmark a search. The page links include **First** and **Last** to jump to either end,
and **Previous**/**Next** to move one page. Each date links to the Transactions page of its month,
where you edit or delete the entry. Entries in closed months are marked "closed". Deleted entries
are never listed.

## Exporting as CSV

**Export CSV** at the top of the page opens the export options in a window (a click outside or
Esc closes it); **Download CSV** there saves
every entry that matches the filters (not only the current page), oldest
first. The file has the columns of `transactions.csv` in the workspace archive:
`date,direction,amount,currency,category,description,category_id,id`. Dates are `YYYY-MM-DD`,
directions are `expense` or `income`, and amounts are plain numbers with the currency's
decimals (`12.50`), whatever your language.

Options:

- **Delimiter**: comma (standard) or semicolon.
- **Decimal separator**: dot (standard) or comma. A decimal comma needs the semicolon delimiter.
  Spreadsheets set up for Polish usually open semicolon + comma files directly.
- **For Excel**: adds a byte order mark at the start, so that Excel reads letters such as "ż"
  correctly.
- **Protect against spreadsheet formulas** (off unless you tick it): puts an apostrophe before
  `=`, `+`, `-` or `@` (also their full-width forms) at the start of a description or category
  name (also after leading spaces, or when it starts with a tab), and after a comma or semicolon
  inside it (`Rolls, -5 off` becomes `Rolls, '-5 off`), so that a spreadsheet shows such text
  instead of running it as a formula. Use it when you open the file in a spreadsheet; the
  protected values then differ from the stored ones, and a description near the 200-character
  limit may become too long to import again.

With the standard options the file can be imported again as a `transactions.csv`; with the
semicolon and decimal comma, choose the same options when importing. Every member, viewers
included, can export. Exports are not recorded in the audit log.

## Changing the category of many entries

Editors and owners can move entries to another category in one step:

1. Filter the list, then open **Change category** above the list. It opens in a window (a click
   outside or Esc closes it). Tick the entries to change, or
   use **Change all N matching entries** for every entry that matches the filters (all pages).
2. Choose the **New category** and press the button. A confirmation page shows how many entries
   move, from which categories and in which months. Nothing changes until you confirm.

The new category must be active and of the same kind as the entries; to change expenses, filter
by expenses first. If any of the entries is in a closed month, nothing changes and the message
lists those months (an owner can reopen them). If the selected entries changed in the meantime
(someone added or deleted one, or an edit moved one into or out of the filters), nothing changes
and you review the change again. One change
covers at most 10 000 entries (the **Change all** button is greyed out above that), and at most
500 ticked entries.

## Audit log

Adding, changing, deleting and restoring entries is recorded in the workspace audit log under
"Transactions", with the date, the category and the amount. The description is never recorded
there. A change of category for many entries is one event, with the new category, the number of
entries, the previous categories and the months (no amounts).
