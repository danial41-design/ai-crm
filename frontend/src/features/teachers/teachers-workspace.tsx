import { TeachersScreen } from "./teachers-screen";

/**
 * «Педагоги».
 *
 * This used to be a read-only dump of whatever an AlfaCRM import had left in
 * `external_import_records` — raw JSON per row, with no way to add, edit or open
 * anyone. It is now a section over the native `teachers` table: the imported
 * snapshots are still there and a teacher created from one keeps the link
 * through `external_id`, but the record an operator edits is the organization's
 * own.
 */
export function TeachersWorkspace() {
  return <TeachersScreen />;
}
