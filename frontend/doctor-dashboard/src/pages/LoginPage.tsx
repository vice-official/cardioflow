import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { HeartPulse, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../shared/api/client';

export const LoginPage: React.FC = () => {
  const navigate = useNavigate();
  const [email, setEmail] = useState('doctor@cardioflow.ru');
  const [password, setPassword] = useState('doctor123');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const data = await apiFetch<{ access_token: string; full_name: string }>('/auth/doctor/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      });
      localStorage.setItem('cf_doctor_token', data.access_token);
      localStorage.setItem('cf_doctor_name', data.full_name);
      navigate('/triage');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка входа');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F9F9F8] px-4">
      <div className="w-full max-w-md bg-white rounded-3xl border border-[#E6E6E3] p-8 shadow-[0_2px_12px_rgba(0,0,0,0.03)]">
        <div className="flex items-center gap-3 mb-7">
          <div className="w-11 h-11 rounded-2xl bg-[#10A37F] flex items-center justify-center text-white">
            <HeartPulse className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-semibold text-[#171717]">CardioFlow</h1>
              <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-[#10A37F]/10 text-[#0D8A6A]">
                Health
              </span>
            </div>
            <p className="text-xs text-[#6E6E6A]">Клиническое рабочее пространство врача</p>
          </div>
        </div>

        {error && (
          <div className="mb-4 p-3 rounded-2xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-[#52524E] mb-1.5">
              Рабочий Email
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full px-4 py-3 rounded-2xl border border-[#E5E5E2] text-sm focus:outline-none focus:border-[#10A37F]"
              required
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#52524E] mb-1.5">
              Пароль
            </label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-4 py-3 rounded-2xl border border-[#E5E5E2] text-sm focus:outline-none focus:border-[#10A37F]"
              required
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 rounded-full bg-[#171717] hover:bg-[#10A37F] text-white font-medium text-sm transition disabled:opacity-60"
          >
            {loading ? 'Выполняется вход...' : 'Продолжить'}
          </button>
        </form>

        <div className="mt-6 pt-5 border-t border-[#EFEFEC] flex items-center gap-2 text-xs text-[#6E6E6A]">
          <ShieldCheck className="w-4 h-4 text-[#10A37F] shrink-0" />
          <span>Защищенный контур 152-ФЗ УЗ-1 • Все обращения к картам логируются</span>
        </div>
      </div>
    </div>
  );
};
