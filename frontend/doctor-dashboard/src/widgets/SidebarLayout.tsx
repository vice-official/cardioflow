import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Bell,
  HeartPulse,
  LogOut,
  Menu,
  Sparkles,
  Users,
  X,
} from 'lucide-react';
import { apiFetch } from '../shared/api/client';

export const SidebarLayout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const navigate = useNavigate();
  const doctorName = localStorage.getItem('cf_doctor_name') || 'Соколова Елена Викторовна';
  const [alertCount, setAlertCount] = useState<number>(0);
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    apiFetch<{ counts: { red: number; yellow: number; green: number } }>('/doctor/triage')
      .then((res) => setAlertCount((res.counts?.red || 0) + (res.counts?.yellow || 0)))
      .catch(() => {});
  }, [location.pathname]);

  const handleLogout = () => {
    localStorage.removeItem('cf_doctor_token');
    localStorage.removeItem('cf_doctor_name');
    navigate('/login');
  };

  const navItems = [
    {
      to: '/copilot',
      label: 'Health AI Ассистент',
      icon: Sparkles,
      accent: true,
    },
    {
      to: '/triage',
      label: 'Очередь триажа',
      icon: Activity,
      badge: alertCount > 0 ? alertCount : undefined,
    },
    {
      to: '/cohort',
      label: 'Когорта клиники',
      icon: Users,
    },
    {
      to: '/analytics',
      label: 'Аналитика и тренды',
      icon: BarChart3,
    },
    {
      to: '/escalations',
      label: 'Журнал сигналов',
      icon: Bell,
    },
  ];

  const isActive = (path: string) =>
    location.pathname === path || location.pathname.startsWith(`${path}/`);

  const SidebarContent = () => (
    <div className="flex flex-col justify-between h-full">
      <div>
        {/* Brand Header (GPT Health style) */}
        <div className="h-16 px-5 flex items-center justify-between">
          <Link to="/triage" className="flex items-center gap-2.5 group">
            <div className="w-8 h-8 rounded-xl bg-[#10A37F] flex items-center justify-center text-white shadow-sm group-hover:scale-105 transition">
              <HeartPulse className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <span className="font-semibold text-[15px] tracking-tight text-[#171717]">CardioFlow</span>
                <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-emerald-500/10 text-[#0D8A6A]">
                  Health
                </span>
              </div>
              <span className="block text-[11px] text-[#6E6E6A] -mt-0.5">Clinical Workspace</span>
            </div>
          </Link>
          <button
            onClick={() => setMobileOpen(false)}
            className="lg:hidden p-1.5 rounded-lg text-[#6E6E6A] hover:bg-black/5"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="px-3 pt-2">
          <div className="px-3 pb-2 text-[11px] font-medium text-[#8E8E89]">Рабочее пространство</div>
          <nav className="space-y-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = isActive(item.to);
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  onClick={() => setMobileOpen(false)}
                  className={`flex items-center justify-between px-3 py-2.5 rounded-xl text-[13.5px] font-medium transition-all ${
                    active
                      ? 'bg-white text-[#171717] shadow-[0_1px_2px_rgba(0,0,0,0.05)] border border-[#E5E5E2]'
                      : 'text-[#52524E] hover:bg-[#EAEAE7] hover:text-[#171717]'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon
                      className={`w-4 h-4 ${
                        item.accent
                          ? 'text-[#10A37F]'
                          : active
                          ? 'text-[#171717]'
                          : 'text-[#7A7A75]'
                      }`}
                    />
                    {item.label}
                  </span>
                  {item.badge !== undefined && (
                    <span className="px-1.5 py-0.5 text-[11px] font-semibold rounded-full bg-rose-500/10 text-rose-700">
                      {item.badge}
                    </span>
                  )}
                </Link>
              );
            })}
          </nav>
        </div>
      </div>

      {/* Bottom Profile Card */}
      <div className="p-3 border-t border-[#E6E6E3]">
        <div className="p-3 rounded-2xl bg-white border border-[#E6E6E3] mb-2">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-full bg-[#10A37F]/15 text-[#0D8A6A] font-semibold text-xs flex items-center justify-center shrink-0">
              {doctorName
                .split(' ')
                .slice(0, 2)
                .map((s) => s[0])
                .join('')}
            </div>
            <div className="min-w-0">
              <p className="text-[13px] font-semibold text-[#171717] truncate">{doctorName}</p>
              <p className="text-[11px] text-[#6E6E6A]">Кардиолог • УЗ-1</p>
            </div>
          </div>
        </div>
        <button
          onClick={handleLogout}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-xl text-[13px] font-medium text-[#6E6E6A] hover:text-rose-700 hover:bg-rose-50/80 transition"
        >
          <LogOut className="w-4 h-4" />
          Завершить сессию
        </button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-[#F9F9F8] text-[#171717]">
      {/* Desktop Left Rail */}
      <aside className="hidden lg:block w-64 bg-[#F3F3F1] border-r border-[#E6E6E3] sticky top-0 h-screen shrink-0">
        <SidebarContent />
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/25 backdrop-blur-xs" onClick={() => setMobileOpen(false)} />
          <aside className="relative w-64 bg-[#F3F3F1] h-full z-10 shadow-xl">
            <SidebarContent />
          </aside>
        </div>
      )}

      {/* Main Content Canvas */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="lg:hidden h-14 px-4 bg-[#F3F3F1] border-b border-[#E6E6E3] flex items-center justify-between sticky top-0 z-30">
          <button
            onClick={() => setMobileOpen(true)}
            className="p-2 rounded-xl text-[#171717] hover:bg-black/5"
          >
            <Menu className="w-5 h-5" />
          </button>
          <span className="font-semibold text-sm">CardioFlow Health</span>
          <div className="w-8" />
        </header>

        <main className="flex-1">
          <div className="max-w-6xl mx-auto px-5 sm:px-8 py-7">{children}</div>
        </main>
      </div>
    </div>
  );
};
