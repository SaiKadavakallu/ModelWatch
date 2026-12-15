import { useState } from "react";
import {
    Activity,
    ArrowRight,
    Bell,
    Eye,
    EyeOff,
    Lock,
    Mail,
    Scale,
    ShieldCheck,
} from "lucide-react";
import { loginUser, registerUser } from "../services/api";

export default function LoginView({ onLogin }) {
    const [mode, setMode] = useState("login");
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [showPassword, setShowPassword] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState("");

    const isRegister = mode === "register";

    const handleSubmit = async (event) => {
        event.preventDefault();
        setError("");

        const trimmedEmail = email.trim();
        if (!trimmedEmail) {
            setError("Please enter your email address.");
            return;
        }
        if (!password) {
            setError("Please enter your password.");
            return;
        }
        if (isRegister && password.length < 6) {
            setError("Password must be at least 6 characters.");
            return;
        }

        setLoading(true);
        try {
            const action = isRegister ? registerUser : loginUser;
            const data = await action({ email: trimmedEmail, password });
            onLogin(data);
        } catch (err) {
            setError(err.message || "Unable to sign in. Please try again.");
        } finally {
            setLoading(false);
        }
    };

    const toggleMode = () => {
        setMode(isRegister ? "login" : "register");
        setError("");
    };

    return (
        <div className="login-page">
            <header className="login-navbar">
                <div className="app-brand">
                    <span className="app-logo" aria-hidden="true">
                        <Activity size={20} strokeWidth={2.3} />
                    </span>
                    <div className="app-brand-copy">
                        <strong>ModelWatch</strong>
                        <span>Lifecycle Intelligence</span>
                    </div>
                </div>
                <span className="login-navbar-label">AI Model Lifecycle</span>
            </header>

            <div className="login-split">
                <aside className="login-showcase" aria-label="ModelWatch overview">
                    <div className="login-showcase-grid" aria-hidden="true" />

                    <div className="login-showcase-body">
                        <div className="showcase-status-pill">
                            <span className="status-pulse" aria-hidden="true" />
                            <span>AZURE AI MODEL LIFECYCLE</span>
                        </div>
                        <h1>
                            Track. Compare. Stay ahead<span className="login-heading-dot">.</span>
                        </h1>
                        <p>
                            Monitor model deprecations, compare capabilities, and
                            catch breaking API changes before they affect production.
                        </p>

                        <div className="login-showcase-details">
                            <div className="login-feature-list">
                                <div className="login-feature">
                                    <span className="login-feature-icon" aria-hidden="true">
                                        <ShieldCheck size={18} />
                                    </span>
                                    <div>
                                        <strong>Proactive lifecycle tracking</strong>
                                        <span>Stay on top of deprecation timelines</span>
                                    </div>
                                </div>
                                <div className="login-feature">
                                    <span className="login-feature-icon" aria-hidden="true">
                                        <Bell size={18} />
                                    </span>
                                    <div>
                                        <strong>API change insights</strong>
                                        <span>Catch parameter changes before release</span>
                                    </div>
                                </div>
                                <div className="login-feature">
                                    <span className="login-feature-icon" aria-hidden="true">
                                        <Scale size={18} />
                                    </span>
                                    <div>
                                        <strong>Smart model comparison</strong>
                                        <span>Review capabilities and alternatives</span>
                                    </div>
                                </div>
                            </div>

                            <div className="login-orbit" aria-hidden="true">
                                <div className="login-orbit-ring login-orbit-ring-outer" />
                                <div className="login-orbit-ring login-orbit-ring-inner" />
                                <span className="login-orbit-center">
                                    <Activity size={34} strokeWidth={2.2} />
                                </span>
                                <span className="login-orbit-node orbit-node-top">AI</span>
                                <span className="login-orbit-node orbit-node-right">API</span>
                                <span className="login-orbit-node orbit-node-bottom">ML</span>
                                <span className="login-orbit-node orbit-node-left">AZ</span>
                            </div>
                        </div>
                    </div>
                </aside>

                <main className="login-form-pane">
                    <div className="login-card">
                        <span className="app-logo login-card-logo" aria-hidden="true">
                            <Activity size={23} strokeWidth={2.3} />
                        </span>
                        <div className="login-header">
                            <h2>{isRegister ? "Create your account" : "Welcome back"}</h2>
                            <p>
                                {isRegister
                                    ? "Set up your ModelWatch workspace access."
                                    : "Sign in to your ModelWatch workspace."}
                            </p>
                        </div>

                        {error && (
                            <div className="login-error" role="alert">
                                {error}
                            </div>
                        )}

                        <form className="login-form" onSubmit={handleSubmit} noValidate>
                            <div className="login-field">
                                <label htmlFor="login-email">Work Email</label>
                                <div className="login-input-wrap">
                                    <Mail
                                        size={15}
                                        className="login-input-icon"
                                        aria-hidden="true"
                                    />
                                    <input
                                        id="login-email"
                                        type="email"
                                        autoComplete="email"
                                        placeholder="you@company.com"
                                        value={email}
                                        onChange={(e) => setEmail(e.target.value)}
                                        disabled={loading}
                                        required
                                    />
                                </div>
                            </div>

                            <div className="login-field">
                                <label htmlFor="login-password">Password</label>
                                <div className="login-input-wrap">
                                    <Lock
                                        size={15}
                                        className="login-input-icon"
                                        aria-hidden="true"
                                    />
                                    <input
                                        id="login-password"
                                        type={showPassword ? "text" : "password"}
                                        autoComplete={
                                            isRegister ? "new-password" : "current-password"
                                        }
                                        placeholder="Enter your password"
                                        value={password}
                                        onChange={(e) => setPassword(e.target.value)}
                                        disabled={loading}
                                        required
                                    />
                                    <button
                                        type="button"
                                        className="login-toggle-pw"
                                        onClick={() => setShowPassword((prev) => !prev)}
                                        aria-label={
                                            showPassword ? "Hide password" : "Show password"
                                        }
                                    >
                                        {showPassword ? (
                                            <EyeOff size={15} />
                                        ) : (
                                            <Eye size={15} />
                                        )}
                                    </button>
                                </div>
                            </div>

                            <button
                                type="submit"
                                className="login-submit"
                                disabled={loading}
                            >
                                <span>
                                    {loading
                                        ? isRegister
                                            ? "Creating account..."
                                            : "Signing in..."
                                        : isRegister
                                            ? "Create account"
                                            : "Sign in"}
                                </span>
                                {!loading && <ArrowRight size={15} aria-hidden="true" />}
                            </button>
                        </form>

                        <div className="login-footer">
                            <span>
                                {isRegister
                                    ? "Already have an account?"
                                    : "New to ModelWatch?"}
                            </span>
                            <button
                                type="button"
                                className="login-switch-btn"
                                onClick={toggleMode}
                                disabled={loading}
                            >
                                {isRegister ? "Sign in" : "Create an account"}
                            </button>
                        </div>
                    </div>
                </main>
            </div>

            <footer className="login-page-footer">
                <strong>ModelWatch</strong>
                <span className="login-footer-divider" aria-hidden="true" />
                <span>Inventory · Deprecation Feed · Parameter Linter · Digests</span>
                <span className="login-footer-trust">Secure · Reliable · Trusted</span>
            </footer>
        </div>
    );
}
