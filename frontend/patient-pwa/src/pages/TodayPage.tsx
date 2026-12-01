import React, { useEffect, useRef, useState } from 'react';
import {
  Activity,
  Bot,
  CheckCircle2,
  HeartPulse,
  LogOut,
  MessageCircle,
  Pill,
  Plus,
  Send,
  Sparkles,
  TrendingUp,
  X,
} from 'lucide-react';
import { patientFetch } from '../shared/api/client';

interface TodayData {
  patient_id: string;
  full_name: string;
  target_bp: { systolic: number; diastolic: number };
  last_reading: {
    systolic: number;
    diastolic: number;
    pulse: number | null;
    measured_at: string;
    in_target: boolean;
  } | null;
  slots: { morning: boolean; evening: boolean };
  medications: Array<{
    id: string;
    drug_name: string;
    dosage: string;
    schedule_period: string;
    today_status: string;
  }>;
  recent_readings: Array<{
    measured_at: string;
    systolic: number;
    diastolic: number;
    pulse: number | null;
    period: string;
    is_above_target: boolean;
  }>;
}

export const TodayPage: React.FC = () => {
  const [data, setData] = useState<TodayData | null>(null);
  const [activeTab, setActiveTab] = useState<'today' | 'history' | 'assistant'>('today');
  const [showBpModal, setShowBpModal] = useState(false);

  const [sys, setSys] = useState('');
  const [dia, setDia] = useState('');
  const [pulse, setPulse] = useState('');
  const [period, setPeriod] = useState<'morning' | 'evening'>('morning');
  const [bpFeedback, setBpFeedback] = useState<string | null>(null);
  const [submittingBp, setSubmittingBp] = useState(false);

  const diaRef = useRef<HTMLInputElement>(null);
  const pulseRef = useRef<HTMLInputElement>(null);

  const [chatMessages, setChatMessages] = useState<Array<{ sender: 'bot' | 'user'; text: string }>>([
    {
      sender: 'bot',
      text: 'Здравствуйте! Я ваш помощник CardioFlow Health. Подскажите, как вы себя чувствуете сегодня или сообщите, если пропустили приём препарата.',
    },
  ]);
  const [chatInput, setChatInput] = useState('');
  const [sendingChat, setSendingChat] = useState(false);

  const loadToday = async () => {
    const res = await patientFetch<TodayData>('/patient/today');
    setData(res);
  };

  useEffect(() => {
    loadToday();
  }, []);

  const handleLogout = () => {
    localStorage.removeItem('cf_patient_token');
    localStorage.removeItem('cf_patient_name');
    window.location.reload();
  };

  const handleSysChange = (val: string) => {
    const digits = val.replace(/\D/g, '').slice(0, 3);
    setSys(digits);
    if (digits.length === 3) diaRef.current?.focus();
  };

  const handleDiaChange = (val: string) => {
    const digits = val.replace(/\D/g, '').slice(0, 3);
    setDia(digits);
    if (digits.length >= 2 && Number(digits) >= 40) pulseRef.current?.focus();
  };

  const handleBpSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmittingBp(true);
    try {
      const res = await patientFetch<{ patient_feedback: string }>('/telemetry/bp', {
        method: 'POST',
        body: JSON.stringify({
          systolic: Number(sys),
          diastolic: Number(dia),
          pulse: pulse ? Number(pulse) : null,
          period,
        }),
      });
      setBpFeedback(res.patient_feedback);
      setSys('');
      setDia('');
      setPulse('');
      await loadToday();
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Проверьте введенные значения');
    } finally {
      setSubmittingBp(false);
    }
  };

  const toggleMedication = async (med: TodayData['medications'][0]) => {
    const nextStatus = med.today_status === 'taken' ? 'pending' : 'taken';
    const todayIso = new Date().toISOString().slice(0, 10);
    await patientFetch('/telemetry/medication', {
      method: 'POST',
      body: JSON.stringify({
        medication_id: med.id,
        scheduled_date: todayIso,
        period: med.schedule_period,
        status: nextStatus,
      }),
    });
    loadToday();
  };

  const sendChatReply = async (text: string, tag?: 'forgot' | 'side_effect' | 'out_of_pills' | 'felt_fine') => {
    if (!text.trim() || sendingChat) return;
    setChatMessages((prev) => [...prev, { sender: 'user', text }]);
    setChatInput('');
    setSendingChat(true);
    try {
      const res = await patientFetch<{ agent_reply: string }>('/ai/adherence/reply', {
        method: 'POST',
        body: JSON.stringify({ message_text: text, quick_reply_tag: tag }),
      });
      setChatMessages((prev) => [...prev, { sender: 'bot', text: res.agent_reply }]);
    } finally {
      setSendingChat(false);
    }
  };

  if (!data) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F9F9F8] text-[#6E6E6A] text-base">
        Загрузка дневника здоровья...
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#F9F9F8] pb-28 text-[#171717]">
      <div className="max-w-lg mx-auto px-4 pt-6">
        {/* Top Bar (GPT Health aesthetic) */}
        <header className="flex items-center justify-between mb-6">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-[#10A37F] text-white flex items-center justify-center shadow-2xs">
              <HeartPulse className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <span className="text-xs font-medium text-[#0D8A6A]">CardioFlow Health</span>
              </div>
              <h1 className="text-lg font-semibold text-[#171717] leading-tight">{data.full_name}</h1>
            </div>
          </div>
          <button
            onClick={handleLogout}
            title="Выйти из профиля"
            className="p-2.5 rounded-full bg-white border border-[#E6E6E3] text-[#6E6E6A] hover:text-rose-600 transition"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </header>

        {/* Segmented Navigation (GPT Health pill switcher) */}
        <div className="grid grid-cols-3 gap-1 bg-[#F3F3F1] p-1 rounded-full border border-[#E6E6E3] mb-6">
          {[
            { id: 'today', label: 'Сегодня', icon: Activity },
            { id: 'history', label: 'Динамика', icon: TrendingUp },
            { id: 'assistant', label: 'Health AI', icon: Sparkles },
          ].map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as any)}
                className={`flex items-center justify-center gap-1.5 py-2.5 rounded-full text-xs font-semibold transition ${
                  active ? 'bg-white text-[#171717] shadow-2xs' : 'text-[#6E6E6A]'
                }`}
              >
                <Icon className={`w-3.5 h-3.5 ${active ? 'text-[#10A37F]' : ''}`} />
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* TAB 1: TODAY */}
        {activeTab === 'today' && (
          <>
            <section className="bg-white rounded-3xl p-6 border border-[#E6E6E3] mb-5">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-medium text-[#6E6E6A]">Последний замер</span>
                <span className="text-xs font-medium px-3 py-1 rounded-full bg-[#F3F3F1] text-[#3A3A37]">
                  Цель: {data.target_bp.systolic}/{data.target_bp.diastolic}
                </span>
              </div>

              {data.last_reading ? (
                <>
                  <div className="flex items-baseline gap-2.5 my-2">
                    <span className="text-4xl font-semibold tracking-tight text-[#171717]">
                      {data.last_reading.systolic}/{data.last_reading.diastolic}
                    </span>
                    <span className="text-sm text-[#6E6E6A]">мм рт. ст.</span>
                    {data.last_reading.pulse && (
                      <span className="text-sm font-semibold text-rose-600 ml-auto">
                        ♥ {data.last_reading.pulse} уд/мин
                      </span>
                    )}
                  </div>
                  <div
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium mt-1 ${
                      data.last_reading.in_target
                        ? 'bg-emerald-50 text-[#0D8A6A]'
                        : 'bg-amber-50 text-amber-800'
                    }`}
                  >
                    {data.last_reading.in_target ? 'В пределах целевого коридора' : 'Выше целевого коридора'}
                  </div>
                </>
              ) : (
                <p className="text-base text-[#8E8E89] py-4">Замеров пока нет</p>
              )}

              <div className="grid grid-cols-2 gap-3 mt-5 pt-4 border-t border-[#EFEFEC]">
                <div
                  className={`p-3 rounded-2xl flex items-center gap-2 ${
                    data.slots.morning ? 'bg-emerald-50/80 text-[#0D8A6A]' : 'bg-[#F9F9F8] text-[#6E6E6A]'
                  }`}
                >
                  <CheckCircle2 className={`w-4 h-4 ${data.slots.morning ? 'text-[#10A37F]' : 'text-[#CCCCCC]'}`} />
                  <span className="text-xs font-semibold">Утро: {data.slots.morning ? 'Внесено' : 'Ожидается'}</span>
                </div>
                <div
                  className={`p-3 rounded-2xl flex items-center gap-2 ${
                    data.slots.evening ? 'bg-emerald-50/80 text-[#0D8A6A]' : 'bg-[#F9F9F8] text-[#6E6E6A]'
                  }`}
                >
                  <CheckCircle2 className={`w-4 h-4 ${data.slots.evening ? 'text-[#10A37F]' : 'text-[#CCCCCC]'}`} />
                  <span className="text-xs font-semibold">Вечер: {data.slots.evening ? 'Внесено' : 'Ожидается'}</span>
                </div>
              </div>
            </section>

            {/* Primary Actions */}
            <div className="grid grid-cols-2 gap-3 mb-6">
              <button
                onClick={() => {
                  setBpFeedback(null);
                  setShowBpModal(true);
                }}
                className="min-h-[60px] p-4 rounded-3xl bg-[#171717] hover:bg-[#10A37F] text-white flex flex-col items-start justify-between transition"
              >
                <Plus className="w-5 h-5 mb-2" />
                <span className="text-sm font-semibold text-left">Внести давление</span>
              </button>

              <button
                onClick={() => setActiveTab('assistant')}
                className="min-h-[60px] p-4 rounded-3xl bg-white hover:bg-[#F3F3F1] border border-[#E6E6E3] text-[#171717] flex flex-col items-start justify-between transition"
              >
                <MessageCircle className="w-5 h-5 text-[#10A37F] mb-2" />
                <span className="text-sm font-semibold text-left">Спросить Health AI</span>
              </button>
            </div>

            {/* Medications */}
            <section className="bg-white rounded-3xl p-6 border border-[#E6E6E3]">
              <div className="flex items-center gap-2 mb-4">
                <Pill className="w-4 h-4 text-[#10A37F]" />
                <h2 className="text-base font-semibold text-[#171717]">Терапия на сегодня</h2>
              </div>

              <div className="space-y-2.5">
                {data.medications.map((med) => {
                  const taken = med.today_status === 'taken';
                  return (
                    <button
                      key={med.id}
                      onClick={() => toggleMedication(med)}
                      className={`w-full min-h-[58px] p-4 rounded-2xl border text-left flex items-center justify-between transition ${
                        taken
                          ? 'bg-emerald-50/60 border-emerald-200/80 text-[#0D8A6A]'
                          : 'bg-[#F9F9F8] border-[#EFEFEC] text-[#171717] hover:bg-[#F3F3F1]'
                      }`}
                    >
                      <div>
                        <div className="text-sm font-semibold">{med.drug_name} ({med.dosage})</div>
                        <div className="text-xs text-[#6E6E6A]">
                          {med.schedule_period === 'morning' ? 'Утренний приём' : 'Вечерний приём'}
                        </div>
                      </div>
                      <span
                        className={`px-3.5 py-1.5 rounded-full text-xs font-semibold ${
                          taken ? 'bg-[#10A37F] text-white' : 'bg-white border border-[#E5E5E2] text-[#3A3A37]'
                        }`}
                      >
                        {taken ? 'Принято ✓' : 'Отметить'}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          </>
        )}

        {/* TAB 2: HISTORY */}
        {activeTab === 'history' && (
          <section className="bg-white rounded-3xl p-6 border border-[#E6E6E3]">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-base font-semibold text-[#171717]">История замеров</h2>
              <span className="text-xs text-[#6E6E6A]">Последние 10 записей</span>
            </div>
            <div className="divide-y divide-[#EFEFEC]">
              {data.recent_readings.map((r, idx) => (
                <div key={idx} className="py-3.5 flex items-center justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-base font-semibold text-[#171717]">
                        {r.systolic}/{r.diastolic}
                      </span>
                      {r.pulse && <span className="text-xs text-rose-600 font-medium">♥ {r.pulse}</span>}
                      <span
                        className={`text-[11px] px-2 py-0.5 rounded-full font-medium ${
                          r.is_above_target
                            ? 'bg-amber-50 text-amber-800'
                            : 'bg-emerald-50 text-[#0D8A6A]'
                        }`}
                      >
                        {r.is_above_target ? 'Выше цели' : 'Норма'}
                      </span>
                    </div>
                    <div className="text-xs text-[#8E8E89] mt-0.5">
                      {new Date(r.measured_at).toLocaleString('ru-RU', {
                        day: '2-digit',
                        month: 'short',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </div>
                  </div>
                  <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-[#F3F3F1] text-[#52524E]">
                    {r.period === 'morning' ? 'Утро' : 'Вечер'}
                  </span>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* TAB 3: HEALTH AI ASSISTANT */}
        {activeTab === 'assistant' && (
          <section className="bg-white rounded-3xl border border-[#E6E6E3] p-5 flex flex-col min-h-[62vh]">
            <div className="flex items-center gap-2.5 pb-3 border-b border-[#EFEFEC]">
              <div className="w-8 h-8 rounded-full bg-[#10A37F] text-white flex items-center justify-center">
                <Bot className="w-4 h-4" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-[#171717]">Health AI Помощник</h2>
                <p className="text-[11px] text-[#6E6E6A]">Передаёт важные сигналы вашему врачу</p>
              </div>
            </div>

            <div className="flex-1 py-4 space-y-3 overflow-y-auto">
              {chatMessages.map((m, idx) => (
                <div
                  key={idx}
                  className={`p-3.5 rounded-2xl text-sm leading-relaxed ${
                    m.sender === 'bot'
                      ? 'bg-[#F9F9F8] border border-[#EFEFEC] text-[#171717] mr-6'
                      : 'bg-[#171717] text-white ml-6'
                  }`}
                >
                  {m.text}
                </div>
              ))}
            </div>

            <div className="flex flex-wrap gap-1.5 mb-3">
              <button
                onClick={() => sendChatReply('Просто забыл принять вовремя', 'forgot')}
                className="px-3 py-1.5 rounded-full bg-[#F3F3F1] hover:bg-[#E7E7E4] text-xs font-medium"
              >
                Просто забыл
              </button>
              <button
                onClick={() => sendChatReply('Закончились таблетки', 'out_of_pills')}
                className="px-3 py-1.5 rounded-full bg-[#F3F3F1] hover:bg-[#E7E7E4] text-xs font-medium"
              >
                Закончились таблетки
              </button>
              <button
                onClick={() => sendChatReply('Плохо себя чувствую / головокружение', 'side_effect')}
                className="px-3 py-1.5 rounded-full bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-semibold"
              >
                Плохо себя чувствую
              </button>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                sendChatReply(chatInput);
              }}
              className="flex items-center gap-2 bg-[#F9F9F8] border border-[#E5E5E2] rounded-full p-1.5 pl-4"
            >
              <input
                type="text"
                placeholder="Напишите сообщение..."
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                className="flex-1 bg-transparent text-sm focus:outline-none"
              />
              <button
                type="submit"
                disabled={sendingChat}
                className="w-9 h-9 rounded-full bg-[#171717] hover:bg-[#10A37F] text-white flex items-center justify-center transition"
              >
                <Send className="w-4 h-4" />
              </button>
            </form>
          </section>
        )}
      </div>

      {/* BP Entry Modal */}
      {showBpModal && (
        <div className="fixed inset-0 bg-black/30 backdrop-blur-xs flex items-end sm:items-center justify-center p-4 z-50">
          <div className="w-full max-w-md bg-white rounded-3xl border border-[#E6E6E3] p-6 shadow-xl">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-semibold text-[#171717]">Новый замер давления</h2>
              <button onClick={() => setShowBpModal(false)} className="p-2 rounded-full bg-[#F3F3F1]">
                <X className="w-4 h-4" />
              </button>
            </div>

            {bpFeedback ? (
              <div className="space-y-4">
                <div className="p-4 rounded-2xl bg-emerald-50/80 border border-emerald-200/80 text-[#0D8A6A] text-sm leading-relaxed">
                  {bpFeedback}
                </div>
                <button
                  onClick={() => setShowBpModal(false)}
                  className="w-full min-h-[48px] rounded-full bg-[#171717] text-white text-sm font-semibold"
                >
                  Готово
                </button>
              </div>
            ) : (
              <form onSubmit={handleBpSubmit} className="space-y-4">
                <div className="grid grid-cols-2 gap-2 bg-[#F3F3F1] p-1 rounded-full">
                  {(['morning', 'evening'] as const).map((p) => (
                    <button
                      type="button"
                      key={p}
                      onClick={() => setPeriod(p)}
                      className={`min-h-[40px] rounded-full text-sm font-semibold transition ${
                        period === p ? 'bg-white text-[#171717] shadow-2xs' : 'text-[#6E6E6A]'
                      }`}
                    >
                      {p === 'morning' ? 'Утро' : 'Вечер'}
                    </button>
                  ))}
                </div>

                <div className="grid grid-cols-3 gap-3">
                  <div>
                    <label className="block text-[11px] font-medium text-[#6E6E6A] uppercase mb-1">Верхнее (SYS)</label>
                    <input
                      type="text"
                      inputMode="numeric"
                      placeholder="125"
                      value={sys}
                      onChange={(e) => handleSysChange(e.target.value)}
                      autoFocus
                      required
                      className="w-full px-3 py-3.5 rounded-2xl border border-[#E5E5E2] text-2xl font-semibold text-center focus:outline-none focus:border-[#10A37F]"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-[#6E6E6A] uppercase mb-1">Нижнее (DIA)</label>
                    <input
                      ref={diaRef}
                      type="text"
                      inputMode="numeric"
                      placeholder="80"
                      value={dia}
                      onChange={(e) => handleDiaChange(e.target.value)}
                      required
                      className="w-full px-3 py-3.5 rounded-2xl border border-[#E5E5E2] text-2xl font-semibold text-center focus:outline-none focus:border-[#10A37F]"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-[#6E6E6A] uppercase mb-1">Пульс</label>
                    <input
                      ref={pulseRef}
                      type="text"
                      inputMode="numeric"
                      placeholder="72"
                      value={pulse}
                      onChange={(e) => setPulse(e.target.value.replace(/\D/g, '').slice(0, 3))}
                      className="w-full px-3 py-3.5 rounded-2xl border border-[#E5E5E2] text-2xl font-semibold text-center focus:outline-none focus:border-[#10A37F]"
                    />
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={submittingBp}
                  className="w-full min-h-[50px] rounded-full bg-[#171717] hover:bg-[#10A37F] text-white text-sm font-semibold transition"
                >
                  {submittingBp ? 'Сохраняем...' : 'Сохранить замер'}
                </button>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
