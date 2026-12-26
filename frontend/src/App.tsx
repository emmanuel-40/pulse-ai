import { ArrowRight, LogOut, Mic, ShieldCheck, Sparkles, Wand2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ApiStatus } from "./components/ApiStatus";
import { AskNotesPanel } from "./components/AskNotesPanel";
import { NoteForm } from "./components/NoteForm";
import { NoteList } from "./components/NoteList";
import { useAuth } from "./hooks/useAuth";
import { useToast } from "./components/Toast";

function AuthCard() {
  const a = useAuth();
  const toast = useToast();
  useEffect(() => { if (a.error) toast.error(a.error); }, [a.error, toast]);
  useEffect(() => { if (a.notice) toast.info(a.notice); }, [a.notice, toast]);
  const title =
    a.mode === "login" ? "Sign in to PulseAI" :
    a.mode === "register" ? "Create an account" :
    a.mode === "verify" ? "Verify your email" :
    a.mode === "forgot" ? "Forgot your password?" : "Reset your password";
  const subtitle =
    a.mode === "login" ? "Your notes are private to your account." :
    a.mode === "register" ? "We'll email you a 6-digit code. No verification link." :
    a.mode === "verify" ? `Enter the 6-digit code sent to ${a.email || "your email"}.` :
    a.mode === "forgot" ? "We'll send a 6-digit reset code to your email." :
    "Enter the code from your email and choose a new password.";

  return (
    <div className="mx-auto mt-10 max-w-md rounded-3xl border border-white/10 bg-white/[0.04] p-6 shadow-2xl shadow-black/20">
      <p className="text-xs font-semibold uppercase tracking-[0.24em] text-slate-400">Account</p>
      <h2 className="mt-2 text-2xl font-semibold text-white">{title}</h2>
      <p className="mt-2 text-sm text-slate-400">{subtitle}</p>

      <form className="mt-5 space-y-3" onSubmit={(e) => {
        e.preventDefault();
        a.setError(null);
        if (a.mode === "login") a.loginMutation.mutate();
        else if (a.mode === "register") a.registerMutation.mutate();
        else if (a.mode === "verify") a.verifyMutation.mutate();
        else if (a.mode === "forgot") a.forgotMutation.mutate();
        else a.resetMutation.mutate();
      }}>
        {(a.mode !== "reset") && (
          <label className="block">
            <span className="mb-1 block text-xs font-medium uppercase tracking-wider text-slate-400">Email</span>
            <input className="w-full rounded-xl border border-white/10 bg-slate-950/60 px-3 py-2.5 text-sm text-white outline-none focus:border-violet-400/60" type="email" value={a.email} onChange={(e) => a.setEmail(e.target.value)} required />
          </label>
        )}
        {(a.mode === "login" || a.mode === "register") && (
          <label className="block">
            <span className="mb-1 block text-xs font-medium uppercase tracking-wider text-slate-400">Password</span>
            <input className="w-full rounded-xl border border-white/10 bg-slate-950/60 px-3 py-2.5 text-sm text-white outline-none focus:border-violet-400/60" type="password" value={a.password} onChange={(e) => a.setPassword(e.target.value)} minLength={8} required />
          </label>
        )}
        {(a.mode === "verify" || a.mode === "reset") && (
          <label className="block">
            <div className="mb-1 flex items-center justify-between gap-2">
              <span className="block text-xs font-medium uppercase tracking-wider text-slate-400">6-digit code</span>
              <button
                type="button"
                className="text-[11px] text-violet-300 hover:text-violet-200"
                onClick={async () => {
                  try {
                    const text = await navigator.clipboard.readText();
                    const digits = (text || "").replace(/\D/g, "").slice(0, 6);
                    if (digits) a.setCode(digits);
                  } catch {
                    /* ignore clipboard errors */
                  }
                }}
              >
                Paste code
              </button>
            </div>
            <input className="w-full rounded-xl border border-white/10 bg-slate-950/60 px-3 py-2.5 text-sm tracking-[0.3em] text-white outline-none focus:border-violet-400/60" inputMode="numeric" autoComplete="one-time-code" pattern="\d{6}" maxLength={6} value={a.code} onChange={(e) => a.setCode(e.target.value.replace(/\D/g, "").slice(0,6))} required />
            <p className="mt-1 text-[11px] text-slate-500">Open your email, copy the code, then tap Paste code.</p>
          </label>
        )}
        {a.mode === "reset" && (
          <label className="block">
            <span className="mb-1 block text-xs font-medium uppercase tracking-wider text-slate-400">New password</span>
            <input className="w-full rounded-xl border border-white/10 bg-slate-950/60 px-3 py-2.5 text-sm text-white outline-none focus:border-violet-400/60" type="password" value={a.newPassword} onChange={(e) => a.setNewPassword(e.target.value)} minLength={8} required />
          </label>
        )}


        <button disabled={a.registerMutation.isPending || a.loginMutation.isPending || a.verifyMutation.isPending || a.forgotMutation.isPending || a.resetMutation.isPending}
          className="w-full rounded-xl bg-violet-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-violet-400 disabled:opacity-60" type="submit">
          {a.mode === "login" ? (a.loginMutation.isPending ? "Signing in..." : "Sign in") :
           a.mode === "register" ? (a.registerMutation.isPending ? "Creating account..." : "Create account") :
           a.mode === "verify" ? (a.verifyMutation.isPending ? "Verifying..." : "Verify email") :
           a.mode === "forgot" ? (a.forgotMutation.isPending ? "Sending code..." : "Send reset code") :
           (a.resetMutation.isPending ? "Resetting..." : "Reset password")}
        </button>
      </form>

      <div className="mt-4 space-y-2 text-sm text-slate-400">
        {a.mode === "login" && (
          <>
            <p><button className="text-violet-300 hover:text-violet-200" onClick={() => { a.setMode("forgot"); a.setError(null); a.setNotice(null); }} type="button">Forgot password?</button></p>
            <p>New here? <button className="font-medium text-violet-300 hover:text-violet-200" onClick={() => { a.setMode("register"); a.setError(null); a.setNotice(null); }} type="button">Create one</button></p>
          </>
        )}
        {a.mode === "register" && (
          <p>Already have an account? <button className="font-medium text-violet-300 hover:text-violet-200" onClick={() => { a.setMode("login"); a.setError(null); a.setNotice(null); }} type="button">Sign in</button></p>
        )}
        {a.mode === "verify" && (
          <div className="flex items-center justify-between gap-3">
            <button className="text-violet-300 hover:text-violet-200" onClick={() => a.resendMutation.mutate()} type="button" disabled={a.resendMutation.isPending}>{a.resendMutation.isPending ? "Sending..." : "Resend code"}</button>
            <button className="text-slate-400 hover:text-slate-200" onClick={() => { a.setMode("login"); a.setError(null); a.setNotice(null); }} type="button">Back to sign in</button>
          </div>
        )}
        {(a.mode === "forgot" || a.mode === "reset") && (
          <div className="flex items-center justify-between gap-3">
            {a.mode === "forgot" ? <span /> : <button className="text-violet-300 hover:text-violet-200" onClick={() => { a.setMode("forgot"); a.setError(null); a.setNotice(null); }} type="button">Resend code</button>}
            <button className="text-slate-400 hover:text-slate-200" onClick={() => { a.setMode("login"); a.setError(null); a.setNotice(null); }} type="button">Back to sign in</button>
          </div>
        )}
      </div>
    </div>
  );
}

function Dashboard({ onLogout, email }: { onLogout: () => void; email: string }) {
  const [view, setView] = useState<"workspace" | "notes">("workspace");
  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6 sm:py-14">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <p className="inline-flex items-center gap-2 rounded-full border border-violet-400/20 bg-violet-400/10 px-3 py-1 text-xs font-medium text-violet-200">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />Your workspace
          </p>
          <h1 className="mt-5 text-4xl font-semibold tracking-tight text-white sm:text-5xl">Turn messy notes into clear next steps.</h1>
          <p className="mt-4 max-w-xl text-base leading-7 text-slate-300">Save a thought, upload a file, or speak it. PulseAI summarizes, pulls out action items, and lets you ask questions over your own notes.</p>
        </div>
        <div className="flex items-center gap-3">
          <div className="hidden text-right sm:block">
            <p className="text-xs text-slate-500">Signed in as</p>
            <p className="text-sm text-slate-300">{email}</p>
          </div>
          <button onClick={onLogout} className="inline-flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-sm text-slate-200 hover:bg-white/10" type="button"><LogOut className="h-4 w-4" />Sign out</button>
        </div>
      </div>

      <div className="mt-8 flex flex-wrap gap-2 text-xs text-slate-300">
        <span className="rounded-full border border-white/10 bg-white/5 px-3 py-1.5">Summaries & action items</span>
        <span className="rounded-full border border-white/10 bg-white/5 px-3 py-1.5">Ask your notes</span>
        <span className="rounded-full border border-violet-400/20 bg-violet-400/10 px-3 py-1.5 inline-flex items-center gap-1.5"><Mic className="h-3.5 w-3.5" />Voice notes</span>
      </div>

      <div className="mt-10"><ApiStatus /></div>

      <div className="mt-8 grid gap-6 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
        <NoteForm />
        <AskNotesPanel />
      </div>

      <div className="mt-10">
        <div className="mb-4 flex items-center justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-500">{view === "notes" ? "Your library" : "Recent notes"}</p>
            <h2 className="mt-2 text-2xl font-semibold text-white">{view === "notes" ? "All notes" : "What you've saved"}</h2>
          </div>
          {view === "workspace" ? (
            <button onClick={() => setView("notes")} className="inline-flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-sm text-slate-200 hover:bg-white/10" type="button">View all notes <ArrowRight className="h-4 w-4" /></button>
          ) : (
            <button onClick={() => setView("workspace")} className="text-sm text-violet-300 hover:text-violet-200" type="button">Back to workspace</button>
          )}
        </div>
        <NoteList variant={view === "notes" ? "full" : "dashboard"} onViewAll={() => setView("notes")} />
      </div>
    </main>
  );
}

function Landing() {
  const [showAuth, setShowAuth] = useState(false);
  const authRef = useRef<HTMLDivElement>(null);
  const openAuth = () => {
    setShowAuth(true);
    requestAnimationFrame(() => {
      authRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  };
  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6 sm:py-16">
      <nav className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-white"><div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-500/20 text-violet-300"><Wand2 className="h-5 w-5" /></div><span className="text-lg font-semibold">PulseAI</span></div>
        <button onClick={openAuth} className="rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm text-slate-200 hover:bg-white/10">Sign in</button>
      </nav>
      <div className="mt-16 grid gap-10 lg:grid-cols-[1.1fr_0.9fr] lg:items-start">
        <div>
          <p className="inline-flex items-center gap-2 rounded-full border border-violet-400/20 bg-violet-400/10 px-3 py-1 text-xs font-medium text-violet-200"><Sparkles className="h-3.5 w-3.5" />AI note assistant</p>
          <h1 className="mt-5 text-4xl font-semibold tracking-tight text-white sm:text-6xl">Your notes, <span className="text-violet-300">actually useful</span>.</h1>
          <p className="mt-5 max-w-xl text-lg leading-8 text-slate-300">PulseAI turns messy thoughts, meeting notes, and files into clear summaries, action items, and answers grounded in what you saved.</p>
          <div className="mt-8 flex flex-wrap gap-3">
            <button onClick={openAuth} className="inline-flex items-center gap-2 rounded-xl bg-violet-500 px-5 py-3 text-sm font-semibold text-white hover:bg-violet-400">Get started free <ArrowRight className="h-4 w-4" /></button>
            <div className="inline-flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-4 py-3 text-sm text-slate-300"><ShieldCheck className="h-4 w-4 text-emerald-400" />Private per account</div>
          </div>
          <div className="mt-10 grid gap-3 sm:grid-cols-3 text-sm">
            {[ ["Capture fast", "Type a note or upload a PDF/DOCX/txt. No busywork."], ["Understand it", "Automatic summary, action items, and keywords."], ["Ask anything", "Get answers grounded in your own notes, not guesses."] ].map(([t,d]) => (
              <div key={t} className="rounded-2xl border border-white/10 bg-white/[0.03] p-4"><p className="font-medium text-white">{t}</p><p className="mt-1 text-slate-400 leading-6">{d}</p></div>
            ))}
          </div>
          <p className="mt-6 inline-flex items-center gap-2 text-sm text-slate-400"><Mic className="h-4 w-4 text-violet-300" />Record a voice note and save it as text.</p>
        </div>
        <div ref={authRef} className="scroll-mt-6">
          {showAuth ? <AuthCard /> : (
            <div className="rounded-3xl border border-white/10 bg-gradient-to-b from-white/[0.06] to-white/[0.02] p-6 shadow-2xl shadow-black/20">
              <p className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-500">What it feels like</p>
              <div className="mt-4 space-y-3">
                <div className="rounded-2xl border border-white/10 bg-slate-950/50 p-4"><p className="text-xs text-slate-500">You save</p><p className="mt-1 text-sm text-slate-200">"Team meeting: design review moved to Tuesday 2pm. Sarah will share the updated mockups, and we need feedback before Friday."</p></div>
                <div className="rounded-2xl border border-violet-400/20 bg-violet-500/10 p-4"><p className="text-xs text-violet-200">PulseAI returns</p><p className="mt-1 text-sm text-slate-100">Summary: Design review moved to Tuesday 2pm. Sarah will share updated mockups, and feedback is needed before Friday.</p><p className="mt-2 text-xs text-slate-300">Action items found in the note: Sarah to share updated mockups. Team to give feedback before Friday.</p></div>
              </div>
              <button onClick={openAuth} className="mt-5 w-full rounded-xl bg-white/10 px-4 py-2.5 text-sm font-medium text-white hover:bg-white/15">Create your account</button>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}

export default function App() {
  const { meQuery, user, logoutMutation } = useAuth();
  if (meQuery.isLoading) {
    return <div className="flex min-h-screen items-center justify-center text-slate-400">Loading...</div>;
  }
  if (!user) return <Landing />;
  return <Dashboard email={user.email} onLogout={() => logoutMutation.mutate()} />;
}

