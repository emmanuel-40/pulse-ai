import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { forgotPassword, login, logout, me, register, resendVerification, resetPassword, verifyEmail } from "../api/client";

type Mode = "login" | "register" | "verify" | "forgot" | "reset";

export function useAuth() {
  const qc = useQueryClient();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const meQuery = useQuery({ queryKey: ["me"], queryFn: me, retry: false });
  const user = meQuery.data ?? null;

  const registerMutation = useMutation({
    mutationFn: async () => register(email.trim(), password),
    onSuccess: (res) => {
      setError(null);
      setNotice(res.message);
      setMode("verify");
      setPassword("");
    },
    onError: (e) => { setNotice(null); setError(e instanceof Error ? e.message : "Registration failed"); },
  });

  const verifyMutation = useMutation({
    mutationFn: async () => verifyEmail(email.trim(), code.trim()),
    onSuccess: (u) => {
      setError(null); setNotice(null); setCode(""); setPassword("");
      qc.setQueryData(["me"], u);
      void qc.invalidateQueries();
    },
    onError: (e) => setError(e instanceof Error ? e.message : "Verification failed"),
  });

  const resendMutation = useMutation({
    mutationFn: async () => resendVerification(email.trim()),
    onSuccess: (res) => { setError(null); setNotice(res.message); },
    onError: (e) => { setNotice(null); setError(e instanceof Error ? e.message : "Could not resend code"); },
  });

  const loginMutation = useMutation({
    mutationFn: async () => login(email.trim(), password),
    onSuccess: (u) => {
      setError(null); setNotice(null); setPassword("");
      qc.setQueryData(["me"], u);
      void qc.invalidateQueries();
    },
    onError: (e) => { setNotice(null); setError(e instanceof Error ? e.message : "Login failed"); },
  });

  const forgotMutation = useMutation({
    mutationFn: async () => forgotPassword(email.trim()),
    onSuccess: (res) => { setError(null); setNotice(res.message); setMode("reset"); },
    onError: (e) => { setNotice(null); setError(e instanceof Error ? e.message : "Request failed"); },
  });

  const resetMutation = useMutation({
    mutationFn: async () => resetPassword(email.trim(), code.trim(), newPassword),
    onSuccess: (res) => { setError(null); setNotice(res.message); setCode(""); setNewPassword(""); setMode("login"); },
    onError: (e) => { setNotice(null); setError(e instanceof Error ? e.message : "Reset failed"); },
  });

  const logoutMutation = useMutation({
    mutationFn: logout,
    onSuccess: () => { qc.setQueryData(["me"], null); qc.clear(); },
  });

  return {
    mode, setMode, email, setEmail, password, setPassword, newPassword, setNewPassword, code, setCode,
    error, setError, notice, setNotice, meQuery, user,
    registerMutation, verifyMutation, resendMutation, loginMutation, forgotMutation, resetMutation, logoutMutation,
  };
}
