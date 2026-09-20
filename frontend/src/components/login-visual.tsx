import { Bot, ChartNoAxesCombined, MessageCircleMore, UsersRound } from "lucide-react";

const metrics = [
  { className: "metric-clients", icon: UsersRound, label: "Клиенты", value: "+24 сегодня" },
  { className: "metric-ai", icon: Bot, label: "AI", value: "12 диалогов" },
  { className: "metric-pipeline", icon: ChartNoAxesCombined, label: "Воронка", value: "7 сделок продвинулись" },
  { className: "metric-replies", icon: MessageCircleMore, label: "Ответы", value: "46%" },
] as const;

export function LoginVisual() {
  return <aside className="auth-visual auth-page-enter" aria-hidden="true">
    <div className="auth-visual__copy"><span>Единый поток работы</span><p>AI связывает диалоги, клиентов и продажи — команда видит только следующий важный шаг.</p></div>
    <div className="ai-scene">
      <svg className="ai-connections" viewBox="0 0 660 600" fill="none"><path d="M330 300C252 212 190 164 98 135"/><path d="M330 300C410 209 477 163 569 137"/><path d="M330 300C249 384 190 433 104 476"/><path d="M330 300C414 382 474 430 562 474"/><circle cx="98" cy="135" r="3"/><circle cx="569" cy="137" r="3"/><circle cx="104" cy="476" r="3"/><circle cx="562" cy="474" r="3"/></svg>
      <div className="ai-core"><div className="ai-core__inner"><span>AI</span><small>IFlowCRM</small></div></div>
      {metrics.map(({ className, icon: Icon, label, value }) => <div className={`auth-metric ${className}`} key={label}><span className="auth-metric__icon"><Icon size={17}/></span><span><small>{label}</small><strong>{value}</strong></span></div>)}
    </div>
    <p className="auth-visual__note">Декоративная визуализация возможностей продукта</p>
  </aside>;
}

export function RegistrationVisual() {
  return <aside className="registration-visual auth-page-enter" aria-hidden="true">
    <div className="registration-orbit"><span>AI</span><i/><i/><i/></div>
    <p className="auth-eyebrow">От выбора продукта до готовой CRM</p><h2>Одна платформа.<br/>Три режима работы.</h2>
    <p>Выберите IFlowCRM, AlfaCRM или гибрид — регистрация сразу подготовит подходящую структуру.</p>
    <div className="registration-path"><span className="is-active">01 <b>Продукт</b></span><i/><span>02 <b>Аккаунт</b></span><i/><span>03 <b>Компания</b></span><i/><span>04 <b>Настройка</b></span></div>
  </aside>;
}
