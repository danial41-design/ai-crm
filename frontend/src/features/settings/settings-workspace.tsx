"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { TabButton } from "@/components/ui/tab-button";
import { ActivityLog } from "./activity-log";
import { GeneralSettings } from "./general-settings";
import { IntegrationsSettings } from "./integrations-settings";
import { KnowledgeSettings } from "./knowledge-settings";
import { PipelineSettings } from "./pipeline-settings";
import { TelephonySettings } from "./telephony-settings";

type Scope = "general" | "pipelines" | "knowledge" | "integrations" | "telephony" | "logs";

const SCOPES: ReadonlyArray<readonly [Scope, string]> = [
  ["general", "Общие"],
  ["pipelines", "Воронки"],
  ["knowledge", "База знаний ИИ"],
  ["integrations", "Интеграции"],
  ["telephony", "Телефония"],
  ["logs", "Журнал событий"],
];

export function SettingsWorkspace() {
  const searchParams = useSearchParams();
  const requested = searchParams.get("section");
  const [scope, setScope] = useState<Scope>(
    SCOPES.some(([value]) => value === requested) ? (requested as Scope) : "general",
  );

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
      {scope === "telephony" && <TelephonySettings />}
    </div>
  );
}
