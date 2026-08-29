"use client";

import { useState } from "react";
import { TabButton } from "@/components/ui/tab-button";
import { ActivityLog } from "./activity-log";
import { GeneralSettings } from "./general-settings";
import { IntegrationsSettings } from "./integrations-settings";
import { KnowledgeSettings } from "./knowledge-settings";
import { PipelineSettings } from "./pipeline-settings";

type Scope = "general" | "pipelines" | "knowledge" | "integrations" | "logs";

const SCOPES: ReadonlyArray<readonly [Scope, string]> = [
  ["general", "Общие"],
  ["pipelines", "Воронки"],
  ["knowledge", "База знаний ИИ"],
  ["integrations", "Интеграции"],
  ["logs", "Журнал событий"],
];

export function SettingsWorkspace() {
  const [scope, setScope] = useState<Scope>("general");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5">
        {SCOPES.map(([value, label]) => (
          <TabButton key={value} active={scope === value} onClick={() => setScope(value)}>
            {label}
          </TabButton>
        ))}
      </div>

      {scope === "general" && <GeneralSettings />}
      {scope === "logs" && <ActivityLog />}
      {scope === "pipelines" && <PipelineSettings />}
      {scope === "knowledge" && <KnowledgeSettings />}
      {scope === "integrations" && <IntegrationsSettings />}
    </div>
  );
}
