import { AuthForm } from "@/components/auth-form";
import { LoginVisual } from "@/components/login-visual";

export default function Login() {
  return <main className="auth-flow auth-login"><div className="auth-login__form"><AuthForm mode="login" /></div><LoginVisual /></main>;
}
