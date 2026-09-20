import {
  ResourceWorkspace,
  type ResourceField,
} from "@/features/education/resource-workspace";

const date: ResourceField = {
  key: "date",
  label: "Дата и время",
  type: "datetime-local",
};
const customer: ResourceField = {
  key: "customer_id",
  label: "ID клиента AlfaCRM",
  type: "number",
};
const employee: ResourceField = {
  key: "user_id",
  label: "ID сотрудника AlfaCRM",
  type: "number",
};

const fieldsByKind: Record<string, ResourceField[]> = {
  communication: [
    { key: "added", label: "Дата и время", type: "datetime-local" },
    {
      key: "class",
      label: "Тип связанного объекта",
      defaultValue: "Customer",
    },
    { key: "related_id", label: "ID клиента AlfaCRM", type: "number" },
    employee,
    {
      key: "type_id",
      label: "Тип комментария",
      type: "number",
      defaultValue: "1",
    },
    { key: "comment", label: "Комментарий", type: "textarea" },
  ],
  "sms-message": [
    date,
    customer,
    { key: "phone", label: "Телефон" },
    employee,
    { key: "message", label: "Текст SMS", type: "textarea" },
    { key: "status", label: "Статус" },
  ],
  "mail-message": [
    date,
    customer,
    { key: "email", label: "E-mail" },
    employee,
    { key: "subject", label: "Тема" },
    { key: "message", label: "Текст письма", type: "textarea" },
  ],
  "phone-call": [
    date,
    customer,
    { key: "phone", label: "Телефон" },
    employee,
    { key: "status", label: "Статус" },
    { key: "comment", label: "Результат звонка", type: "textarea" },
  ],
  log: [
    date,
    { key: "class", label: "Тип объекта" },
    {
      key: "related_id",
      label: "ID связанного объекта",
      type: "number",
    },
    employee,
    { key: "comment", label: "Изменение", type: "textarea" },
  ],
};

export function InformerWorkspace() {
  return (
    <ResourceWorkspace
      editable
      fieldsByKind={fieldsByKind}
      kinds={[
        { key: "communication", label: "Комментарии" },
        { key: "sms-message", label: "SMS" },
        { key: "mail-message", label: "E-mail" },
        { key: "phone-call", label: "Звонки" },
        { key: "log", label: "История изменений" },
      ]}
      columns={[
        { key: "date", label: "Дата" },
        { key: "name", label: "Получатель" },
        { key: "phone", label: "Телефон" },
        { key: "comment", label: "Событие" },
        { key: "user", label: "Сотрудник" },
      ]}
      emptyText="События пока не импортированы"
    />
  );
}
