# SIGNAL design language — agent index

Agent-readable companion to the human showcase at `docs/design/design_language.html`
and the tokens in `server/ui/src/global.css`. The HTML renders every pattern for
people; this file is the index an agent greps **before** building UI.

## How to use this (rules)

1. **Before writing any UI, look for a canonical component or class here and reuse it.**
   Most "new" UI is an existing primitive + tokens.
2. **Never hardcode colors, spacing, radii, font families/sizes, or z-index** —
   use the tokens below. They auto-swap for dark mode via `[data-theme="dark"]`.
   Exact control geometry documented by the showcase (for example the 32px input
   height) may be copied when no component owns it.
3. **No generic primitive exists for some patterns** (Input, Cards, Empty State,
   Form Section). For those, replicate the documented CSS class **into your component's
   `.module.css`** (copy the spec from the showcase / an existing component) — that's
   the house pattern, not a deviation.
4. **Shared components own their appearance and interaction states.** Do not override
   their palette, geometry, hover, or disabled styles in feature CSS. Improve the
   shared component when the design changes, so existing consumers adopt it too.
   Keep feature styles to composition (spacing and placement). Discuss any necessary
   exception and document why; structural options such as modal content layout
   belong in the shared API rather than a CSS override.
5. The HTML showcase is the source of truth for exact spec values; this file points
   you at the right pattern by name.
6. **Organize with spacing and typography before adding borders or surface layers.**
   One enclosing boundary is usually enough. Use `--border-subtle` for necessary
   internal separators; do not box every subsection or alternate surface levels
   just to divide content. Preserve input boundaries, readable controls, hover
   feedback, and visible keyboard focus.
7. The full app has a 1024px minimum width and no narrow-screen layouts. Do not add
   `max-width` media queries; size a component to its own space with a container
   query when it must adapt. Phones load the separate phone app in
   `features/phone/`, which reuses the shared components. Use `pointer: coarse`
   rules in shared components to give touch screens 44px targets and 16px text in
   fields, so phones do not zoom in when a field gets focus.
8. These are app-wide design rules, not a record of which feature adopted them
   first. Update the relevant rule and showcase when a pattern changes; do not
   append contradictory feature-specific exceptions. Existing screens may lag
   behind the guide; apply the rules to new work and screens being revised.
9. Write the product name lowercase, "omnideck", in all text a person sees,
   including at the start of a sentence. Code identifiers such as `OmnideckHost` keep
   their casing.

## Reusable components (import and use directly)

Paths are under `server/ui/src/`.

- `components/primitives/` holds building blocks any app could use. They take
  plain props, import nothing from `features/` or app state, and suit more than
  one screen. Examples: `Button`, `Popover`, `Menu`.
- `components/` holds parts of this app's screens. They may read app state and
  hold no single feature's rules. When one needs a feature, it renders that
  feature's component or calls its hook. Examples: `ChatInput`, `QueueStrip`,
  `CompactionChip`, `DayHeader`.
- `features/<feature>/` holds anything that knows a feature's data, rules or
  words. Examples: `GoalStatus`, `GoalQuestions`.

Quick test: if it reads a goal, it goes in `features/goals/`. If it fits any
app, it goes in `primitives/`. Otherwise it goes in `components/`.

| Need | Component | Import | Use when |
|---|---|---|---|
| Text button | `Button` | `primitives/Button.jsx` | `filled` for one primary action/surface; `ghost` for quiet secondary actions, including Cancel beside Save and collection bulk actions; `outline` when a peer action needs stronger definition; `danger` for destructive actions. The API defaults to `outline`, so choose the variant explicitly. Icon via children: `<Button><Icon/> Label</Button>`. For async actions pass `loading` and optionally `loadingLabel`. Use `wrap` for content-driven choices with long labels; the button grows from its 32px minimum height. |
| Icon-only button | `IconButton` | `primitives/IconButton.jsx` | `size="sm"` (28px), `md` (32px) beside text buttons, `lg` (44px) in the phone app; icon as child. Match ghost buttons: `--radius-md`, `--text-secondary`, `--surface` hover. |
| Icon picker popover | `IconPickerPopover` | `primitives/IconPickerPopover.jsx` | Curated Bootstrap icon selection shared by folders and profile identity controls. Anchor it with `anchorRef` or `anchorRect`; supply `icons`, `current`, `onPick`, and `onClose`. |
| Select / dropdown | `Select` | `primitives/Select.jsx` | Canonical application-rendered select-only combobox. Pass `options`, `value`, `onChange`, and an accessible label. Native `<select>` is prohibited because host-rendered menus cannot satisfy the shared visual contract. |
| Composer command hint | `SlashHint` | `components/SlashHint.jsx` | Hint above a composer while its text starts with `/`. Pass `id`, `commands=[{command, description}]`, `activeIndex` and `onPick(command)`. Focus stays in the text box. While the hint shows, the text box sets `aria-autocomplete="list"`, `aria-controls` to the hint and `aria-activedescendant` to the active option (`slashOptionId(id, index)`). Enter picks the active command, Escape hides the hint, and clicking a row picks it. Arrow keys move the active option only when there is more than one command. Hide it when no command is available. |
| Composer queue strip | `QueueStrip` | `components/QueueStrip.jsx` | Messages waiting for the agent's next step while the agent works. It sits outside the message box as a tab joined to the box's top edge. Title: "Queued for the agent's next step". Pass `rows=[{id, label, editable}]`, `onEdit(id)` and `onRemove(id)`. Every row has a remove control. Clicking an editable row's label takes the message out of the queue and back into the message box. The composer maps goal answers to one row that is not editable, labelled "Answers to N questions". Accent-muted background, small text. Renders nothing when there are no rows. Users never see the word "nudge". |
| Action menu | `Menu` | `primitives/Menu.jsx` | An action menu in a `Popover`. Pass `triggerRef`, `onClose`, `label`, and `items=[{id, label, icon, disabled, shortcut, onSelect, separatorBefore, testId}]`. A context menu that opens where the user clicked passes `anchorRef` with a zero-size rectangle at that point and `gap={0}`; `triggerRef` stays the control that gets focus back. `icon` is a Bootstrap icon class or an element. An item with `confirm` renders a `ConfirmButton` with those props, for destructive actions. Optional `initialFocus` picks the first focused item, for example the last item when the trigger opened with ArrowUp. The menu owns the keyboard: arrows move past disabled items and wrap, Home and End jump, Escape closes and returns focus to the trigger, and Tab closes and moves to the control after or before the trigger. Picking an item closes the menu and returns focus to the trigger before the action runs. The trigger sets `aria-haspopup="menu"` and `aria-expanded`. |
| Day header | `DayHeader` | `components/DayHeader.jsx` | A small centered caption where the day changes in a long transcript or history list: "Today", "Yesterday", or a short weekday and date. `role="separator"` named by the day. Caption size, tertiary text, `--sp-6` above, and no space above the first one in a list. |
| Goal question card | `GoalQuestions` | `features/goals/GoalQuestions.jsx` | The goal's open questions, inside the composer form above the message box. Several questions show one tab each, named by the question's `label` or "Question N", with a check once answered and the current tab in accent. Previous and Next arrows move between tabs, and Hide folds the card to one line. Choices are wrap buttons; the picked one is filled. The card has its own answer field, never the message box. Picking a choice, or Enter in the answer field, saves the answer and moves to the next unanswered question. Enter on the last one sends every drafted answer. The filled Send button sends whatever is drafted at any time: "Send answer", "Send N of M answers" or "Send N answers". Questions stay usable while the agent works. Answers already sent leave the card until the goal updates. |
| Goal status | `GoalStatus` | `features/goals/GoalStatus.jsx` | The goal's status as an icon and a label, both in the tone the goal status table gives (accent, success, warning, danger or neutral). Pass `goal`; `short` uses the short label, `compact` the list size. The label is plain text, so screen readers read it as written. Hover text adds the objective and the step in progress. Use it everywhere a goal's status shows. |
| Plan progress | `GoalPlan` | `features/goals/GoalPlan.jsx` | The plan heading, a 4px progress bar (`--border` track, `--accent` fill, `role="progressbar"`) with "N of M", and the steps. Done and skipped steps count as finished. Each step starts with hidden status text (Done, Skipped, Blocked, In progress, Not started), so the status is part of what screen readers read. The step in progress shows a small accent "Now". |
| Goal divider | `GoalTransition` | `features/goals/GoalTransition.jsx` | One centered line between transcript turns when a run ends with a new outcome: scheduled, waiting, error or done. Icon and label in the status tone, optional detail in primary text, rules on both sides in `--border-subtle`. The time shows on hover, and always on touch screens. Day headers carry the date. |
| Header goal button | `GoalHeadline` | `features/goals/GoalHeadline.jsx` | A ghost button right after the chat title: a bullseye and the status label in the status tone. Full label above 640px container width, short label below. The title shrinks before the button does. Hover text: plan progress, the step in progress while working, and "Open goal details". It opens the Goal tab. |
| Two-click destructive | `ConfirmButton` | `primitives/ConfirmButton.jsx` | delete/disconnect where a modal is overkill; arms on first click, fires on second. In action menus use `appearance="menuItem"`: quiet red text until armed, then filled danger. Standalone buttons retain their tinted resting background. |
| Search field | `SearchInput` | `primitives/SearchInput.jsx` | `value`, `onChange(string)`, `placeholder`, `ariaLabel`, `testId`, `clearable`, `disabled`, `className`. Canonical `.input` + leading glyph + focus glow |
| Growing text box | `TextArea` | `primitives/TextArea.jsx` | A `<textarea>` that grows with its text up to `maxHeight`, then scrolls. `minHeight` sets the smallest height, `grow={false}` turns growing off, such as for an expanded composer, and `onGrownChange(boolean)` reports when it is taller than `minHeight`. Other props and `ref` go to the `<textarea>`. Styling stays with the caller. Used by the message box and the goal question answer field. |
| Ordinary dropdown | `Select` | `primitives/Select.jsx` | Canonical body-font, 32px select-only combobox. Consumers may specialize font size and width, but not family or height. Supports keyboard navigation, typeahead, portaled viewport-aware menus, and full-label hover text. |
| Brand tabs | `BrandTabs` | `primitives/BrandTabs.jsx` | §14 uppercase primary tabs within a panel or settings page; `tabs=[{id,label,count?,disabled?,panelId?}]`, `activeTab`, `onTabChange`, `ariaLabel`, `idBase`. `idBase` links each tab to its tabpanel. Distinct from `LibraryHeader` and desktop `TabStrip` |
| View tabs + scoped search | `LibraryHeader` | `primitives/LibraryHeader.jsx` | §27: in-content view switch (`views=[{id,label,count}]`, `activeView`, `onViewChange`, `searchValue`, `onSearchChange`, `actions`) |
| Inline feedback message | `Callout` | `primitives/Callout.jsx` | §11 feedback (info/success/warning/danger banners) |
| Modal scaffold | `Modal` | `primitives/Modal.jsx` | scrim + centered panel with Esc/backdrop dismiss + dialog semantics; pass `onClose`, `children`, optional `width`/`labelledBy`/`testId`. Caller supplies the contents. Default padding suits simple dialogs; `layout="contained"` supplies a padding-free, viewport-bounded flex shell for headers/scrolling bodies/footers. Both use the same shared surface |
| Unsaved changes question | `UnsavedChangesDialog` | `primitives/UnsavedChangesDialog.jsx` | Asks before leaving discards edits: ghost Keep editing, danger Discard changes. Pass `subject` (what was edited), `testIdPrefix`, `onKeep`, `onDiscard`. A Desktop view that can hold unsaved edits reports them with `useReportUnsavedViewChanges`, so closing its tab asks too. |
| Save status | `SaveStatus` | `primitives/SaveStatus.jsx` | "Unsaved changes" while `dirty`, then "Changes saved" while `saved`. Pair with `useSavedConfirmation`, which ends the saved message after 3s. |
| Status / tag pill | `Badge` | `components/Badge.jsx` | Discrete tags and counts needing an enclosing shape; not the default for connection status. Routine connection health stays quiet; problems use plain icon + text (see Exception-first status). `variant`: `neutral`(default)`\|success\|info\|warning\|danger`. Monospace, 10px, radius-sm. |
| List row | `ListItem` | `components/ListItem.jsx` | `active`, `onClick`, optional `icon`, `name`/`description`/`badges` (or `children`). Rounded boundary with accent outline + muted background on selection; no feature-level restyling |
| Expandable selected row | `ExpandableSelectionRow` | `components/ExpandableSelectionRow.jsx` | Selected skills, tools and integrations with wrapping `name`/`description`, leading `icon`, disclosed `children` and required `onRemove`. One centered header aligns the chevron and separate remove button in matching 32px slots. Row owns expansion and appearance; parent owns selection. |
| Selected tool grid | `SelectionToolList` | `components/skills/SelectionToolList.jsx` | Read-only responsive columns inside an expanded selection row. MCP tools show titles only; native integration operations retain short descriptions. Clipped labels reveal plain text on hover, focus or tap through the shared Popover. No individual-tool disclosure or modal. |
| Master-detail layout | `SplitPanel` | `components/SplitPanel.jsx` | `SplitPanel` + `.List` + `.Detail`; `.Header` takes a title as children and optional `actions`. Owns outer `--sp-5` gutters: hosts must not add duplicate outer padding. Spaced columns with one divider; list is 34% (min 260px). **List-on-left/detail-on-right only** |
| Connection status | `ConnectionStatus` | `components/ConnectionStatus.jsx` | Existing explicit status/test-result component used by provider settings. Do not add it as permanent healthy reassurance on revised screens; use Exception-first status below. Keep Configured distinct from verified Connected. Existing consumers have not all migrated. |
| Draggable split resizer | `SplitHandle` | `components/SplitHandle.jsx` | `onDrag(position)` — for resizable splits (e.g. chat + preview) |
| Tab strip | `TabStrip` | `components/TabStrip.jsx` | Accessible tab chrome with overflow scrolling, keyboard selection, close controls, and per-tab action menus. Pass `tabs`, `activeTab`, `onTabChange`, and `onCloseTab`; content is owned separately. |
| Sortable data table | `SortableTable` | `primitives/SortableTable.jsx` | sticky header with click-to-sort columns (caret) + hover/active rows. Presentational — caller sorts the rows + owns `sort`. `columns=[{key,header,sortable,render,cellClassName,headerClassName,revealOnHover}]`, `rows`, `rowKey`, `onSort`, `onRowClick`, `rowClassName`, `activeRowKey`, `rowTestId`, `testId`. |
| Render any file | `FilePreview` | `components/FilePreview.jsx` | `item={{filename, content_type, path}}`, optional `fullscreen`/`onFullscreen`/`onClose`. Self-contained (fetches + renders md/html/img/pdf/text) |
| On/off switch | `ToggleSwitch` | `components/ToggleSwitch.jsx` | boolean setting (34×20 pill, accent when on) |
| Loading spinner | `Spinner` | `primitives/Spinner.jsx` | Compact activity indicator; also used inside async buttons. Supply an accessible label on the containing control or status. |
| Status dot | `StatusDot` | `components/StatusDot.jsx` | running/complete/error indicator |
| Toasts | `ToastProvider` / `useToast` | `components/ToastProvider.jsx` | transient notifications |

## CSS-only patterns (no component — replicate the class in your `.module.css`)

Copy the spec from the showcase section named below (or from a component that already
uses it). These have **no shared primitive yet** — replicating is the established
pattern; consider extracting a primitive when 3 or more copies exist.
| Pattern | Showcase section | How |
|---|---|---|
| Editor toolbar | `Editor Toolbar` | Leading ghost Back; trailing status, dirty-only ghost Discard, filled Save, then overflow. Anchor Save and overflow so transient feedback and Discard do not move them. New items use Create plus the item name and omit saved-item actions. Show success only after saving, fading out by 3s (no animation under reduced motion); unsaved/error feedback persists. |
| Settings panel save row | `Settings Panel Save Row` | For a group of settings inside a page whose other controls save right away, such as the Model settings panels of the utility models. The row sits at the bottom of the group and shows only when something changed: `SaveStatus`, ghost Discard, filled Save. Save sends the whole group in one request and locks its fields while saving. A failed save keeps the typed values and shows a danger Callout above the row. A collapsed group shows `SaveStatus` on its heading. Number limits apply when the user leaves the box. Leaving or closing the page with unsaved changes asks with `UnsavedChangesDialog`. |
| Action menu | `Action Menu` | Use the `Menu` primitive. `Button variant="menuItem"` and `ConfirmButton appearance="menuItem"` own the row appearance. Left-aligned icon and label, full-width 32px rows, readable primary text and surface hover. Destructive actions go last, after a subtle divider. Keep the menu open while a confirmation is armed. Use an ellipsis on actions that open another dialog. |
| Sidebar count pill | `Sidebar` | Only the Goals row has one: how many goals need the user. A small pill with `--warning` text on `--warning-muted`, 18px tall, 11px semibold, hidden at zero. Expanded, it sits at the row's right end; collapsed, a 14px version sits on the icon's top right corner. Tooltip "1 goal needs you" or "N goals need you"; the row's name becomes "Goals, N need you". No other row gets a count. |
| Visually hidden text | none | Text only screen readers read, such as a plan step's status. Copy this rule into the module: `position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0`. |
| Text input | `Inputs` | `.input` spec (or use `SearchInput` if it's a search) |
| Modal / dialog | `Modal / Dialog` | Use `Modal` for the enclosing surface. Separate header/body with spacing, not a mandatory rule; use `--border-subtle` if a footer divider is needed. Do not add nested boxes for ordinary content. Pair a filled primary action with ghost Cancel. Older hand-rolled modals have not all migrated. |
| Data table | `Tables` | use the **`SortableTable` primitive** (sticky `--canvas` header, click-to-sort columns, `--border-subtle` row separators). Caller sorts the rows + owns the sort state |
| Contained collection picker | `Collection Picker` | Toolbar and rows share `--elevated`, with a `--border-subtle` separator. Standalone collections may have an outer border; inside an enclosing modal/panel, omit the nested border and corner treatment. Keep toolbar outside the row scroller; use `SearchInput` and ghost bulk actions. No shared collection-toolbar primitive yet. |
| Card | `Cards` / `Display Card` / `File Output Card` | For distinct objects, use `--elevated` + `--border` + `--radius-lg`; hover lift only when interactive. Use spacing and headings for ordinary subsections, not nested cards. |
| Empty state | `Empty State` | centered icon + message, `--text-tertiary` |
| Chip / tag | `Chip / Tag` | Small pill for discrete metadata/tags; use `Badge` when appropriate, not as a wrapper for every status label. |
| Exception-first status | `Status Vocabulary` | Routine connection health stays quiet: no permanent Connected label, checkmark, pill or dot. List rows keep their useful secondary description when healthy; replace it with a decorative warning triangle and specific recovery text when attention is needed. Use `--warning`, inherited body typography and `--sp-1` gap, without background, border or pill. Selection styling remains independent. Unknown states must stay visible, not imply health. In details, explain the problem and recovery in a Callout without repeating a header badge. Keep unrelated errors distinct. Explicit user-requested connection-test results may still confirm success. |
| Section / form section | `Sections` / `Form Section` / `Settings Row` | Group related settings with headings and spacing. Keep the main task visible; start optional, infrequently used settings collapsed under a descriptive disclosure. Do not hide required inputs or actionable errors; point to recovery when it sits inside a collapsed section. |

## Action hierarchy rationale

MCP tools use their supplied title, falling back to the tool name. Model-facing
descriptions are not UI copy: omit them from setup/edit pickers, selected-tool
lists, tooltips, and UI search. Preserve them unchanged for model use. Native
integration operations may retain their curated short descriptions.

Enabled ghost actions use `--text-secondary`, not tertiary text, to avoid looking
disabled. Menu rows use `--text-primary` because their lack of a button boundary
already provides secondary emphasis. Icon and text controls share corner and
hover treatments instead of looking like unrelated families.

Expandable selection rows are disclosures, not navigation links. Keep titles
in `--text-primary` on hover; use `--surface` for the disclosure button's hover
background and brighten its chevron to `--text-primary`. Use `--radius-md` and
retain the accent keyboard-focus outline. The separate remove button keeps its
own shared IconButton interaction states.
Give the disclosure button `--sp-2` padding on all sides so the hover surface
surrounds its content. Use `--sp-1` vertical header padding to preserve row density,
and include the button inset when aligning expanded content with the title.

**Deliberate exception to the tinted destructive-button resting state:** inside
an action menu, Delete uses a red icon/label on a transparent background. A filled
Delete among quiet peers overemphasizes the destructive choice. Keep the existing
filled-danger confirmation state and two-activation protection. This exception
belongs to `ConfirmButton`, not a feature-level style override.

Editor feedback communicates changes, not permanent reassurance: leave a clean
editor quiet; only a successful save earns a short confirmation. Save remains
explicit, and failed saves must not clear the draft or unsaved warning.

## Token cheatsheet (`global.css`)

All values come in light ("Blueprint", default) and dark ("Terminal", `[data-theme="dark"]`).
Use the variable, never the literal.

- **Surfaces (depth):** `--canvas` (page) · `--surface` (raised) · `--elevated` (cards/menus)
- **Text:** `--text-primary` · `--text-secondary` · `--text-tertiary` · `--text-on-accent`
- **Borders:** `--border` · `--border-subtle` · `--border-strong`
- **Accent:** `--accent` · `--accent-hover` · `--accent-muted` (tint bg) · `--accent-glow` (focus ring)
- **Status:** `--success`/`--success-muted` · `--warning`/`--warning-muted` · `--danger`/`--danger-muted` · `--scrim` (modal backdrop)
- **Shadows:** `--shadow-sm` · `--shadow-md` · `--shadow-lg` · `--shadow-glow`
- **Radius:** `--radius-sm` 4 · `--radius-md` 6 (buttons, inputs, selects, dropdowns) · `--radius-lg` 8 · `--radius-xl` 12 · `--radius-full`
- **Spacing (4px base):** `--sp-1`..`--sp-12` (4,8,12,16,20,24,32,40,48)
- **Z-index:** `--z-sticky` 10 · `--z-flyout` 100 · `--z-toast` 1000 · `--z-modal` 9999 · `--z-wizard` 10000 · `--z-tooltip` 10001
- **Fonts:** `--font-brand` (mono wordmark/uppercase) · `--font-body` (UI) · `--font-code` (code/paths)
- **Type sizes:** `--font-size-label` 10 · `--font-size-caption` 11 · `--font-size-small` 12 · `--font-size-body` 13 · `--font-size-ui` 14 · `--font-size-heading` 18
- **Phone type sizes:** `--font-size-label` 12 · `--font-size-caption` 12 · `--font-size-small` 13 · `--font-size-body` 15 · `--font-size-ui` 16 · `--font-size-heading` 22, set in `features/phone/phoneTokens.css`. Text uses these tokens, never fixed pixel sizes, so shared components follow the phone values. Icon glyphs and the 16px touch-field rule keep fixed sizes.
- **Layout:** `--header-height` 36 · `--sidebar-width` 44 · `--flyout-width` 270
- **Motion:** `--ease` · `--ease-out` (use for transitions)
