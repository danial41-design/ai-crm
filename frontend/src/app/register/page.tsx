import { AuthForm } from "@/components/auth-form";
import { RegistrationVisual } from "@/components/login-visual";

export default function Register() {
  return <main className="auth-flow auth-register"><div className="auth-register__form"><AuthForm mode="register" /></div><RegistrationVisual /></main>;
}
