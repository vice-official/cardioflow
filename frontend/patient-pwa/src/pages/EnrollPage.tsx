import React, { useState } from 'react';
import { HeartPulse } from 'lucide-react';
import { patientFetch } from '../shared/api/client';

export const EnrollPage: React.FC<{ onSuccess: () => void }> = ({ onSuccess }) => {
  const [inviteCode, setInviteCode] = useState('CF-2026-DEMO');
  const [phone, setPhone] = useState('+79991234567');
  const [consent, setConsent] = useState(true);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleEnroll = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const data = await patientFetch<{ access_token: string; full_name: string }>('/auth/patient/enroll', {
        method: 'POST',
        body: JSON.stringify({
          invite_code: inviteCode,
          phone,
          consent_accepted: consent,
        }),
      });
      localStorage.setItem('cf_patient_token', data.access_token);
      localStorage.setItem('cf_patient_name', data.full_name);
      onSuccess();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка активации');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-[#f6f8fb]">
      <div className="w-full max-w-md bg-white rounded-3xl p-7 shadow-sm border border-slate-200/80">
        <div className="w-14 h-14 rounded-2xl bg-blue-600 text-white flex items-center justify-center mb-5">
          <HeartPulse className="w-8 h-8" />
        </div>
        <h1 className="text-2xl font-bold text-slate-900">CardioFlow</h1>
        <p className="text-base text-slate-600 mt-1 mb-6">
          Введите код приглашения, который выдал ваш лечащий врач
        </p>

        {error && (
          <div className="mb-4 p-4 rounded-2xl bg-rose-50 text-rose-700 text-base font-medium">
            {error}
          </div>
        )}

        <form onSubmit={handleEnroll} className="space-y-4">
          <div>
            <label className="block text-sm font-semibold text-slate-700 mb-1.5">Код приглашения</label>
            <input
              type="text"
              value={inviteCode}
              onChange={(e) => setInviteCode(e.target.value)}
              className="w-full px-4 py-3.5 rounded-2xl border border-slate-300 text-lg font-semibold tracking-wide"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-semibold text-slate-700 mb-1.5">Номер телефона</label>
            <input
              type="tel"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              className="w-full px-4 py-3.5 rounded-2xl border border-slate-300 text-lg"
              required
            />
          </div>
          <label className="flex items-start gap-3 pt-2 cursor-pointer">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
              className="w-6 h-6 mt-0.5 rounded-lg accent-blue-600"
            />
            <span className="text-sm text-slate-600">
              Даю согласие на передачу замеров давления лечащему врачу (152-ФЗ)
            </span>
          </label>
          <button
            type="submit"
            disabled={loading}
            className="w-full min-h-[54px] rounded-2xl bg-blue-600 hover:bg-blue-700 text-white text-lg font-bold transition shadow-sm"
          >
            {loading ? 'Подключаем...' : 'Начать ведение дневника'}
          </button>
        </form>
      </div>
    </div>
  );
};
