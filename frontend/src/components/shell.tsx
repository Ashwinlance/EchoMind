import clsx from 'clsx'
import {
  Activity, AudioLines, Bot, BookOpen, Boxes, Captions, ChevronsLeft, ChevronsRight, Clapperboard, Code2,
  FileAudio, FlaskConical, Folder, FolderOpen, Gauge, Home, Languages, Library, MessagesSquare,
  Mic2, Palette, Repeat, Scissors, Settings, Sparkles, SpeakerIcon, Speech, Users, Wand2, Waves, Workflow, type LucideIcon,
} from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { usePoll } from '../lib/hooks'
import type { SystemStats } from '../lib/types'

export function Logo({ collapsed }: { collapsed?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <svg viewBox="0 0 64 64" className="size-7 shrink-0" aria-hidden>
        <defs>
          <linearGradient id="em-logo" x1="8" y1="56" x2="56" y2="8" gradientUnits="userSpaceOnUse">
            <stop stopColor="#2DD4BF" /><stop offset="1" stopColor="#A78BFA" />
          </linearGradient>
        </defs>
        <rect width="64" height="64" rx="16" fill="#18181c" stroke="#2a2a31" />
        <path d="M14 32c0-9.94 8.06-18 18-18" stroke="url(#em-logo)" strokeWidth="3" strokeLinecap="round" opacity=".45" fill="none" />
        <path d="M50 32c0 9.94-8.06 18-18 18" stroke="url(#em-logo)" strokeWidth="3" strokeLinecap="round" opacity=".45" fill="none" />
        <rect x="21" y="27" width="4" height="10" rx="2" fill="url(#em-logo)" />
        <rect x="27.5" y="20" width="4" height="24" rx="2" fill="url(#em-logo)" />
        <rect x="34" y="24" width="4" height="16" rx="2" fill="url(#em-logo)" />
        <rect x="40.5" y="29" width="4" height="6" rx="2" fill="url(#em-logo)" />
      </svg>
      {!collapsed && <span className="text-[15px] font-semibold tracking-tight">Echo<span className="brand-text">Mind</span></span>}
    </div>
  )
}

export interface NavItem { to: string; label: string; icon: LucideIcon }
export interface NavSection { title: string; items: NavItem[] }

export const NAV: NavSection[] = [
  { title: 'Home', items: [
    { to: '/', label: 'Dashboard', icon: Home },
    { to: '/recent', label: 'Recent Projects', icon: FolderOpen },
    { to: '/activity', label: 'Activity', icon: Activity },
  ] },
  { title: 'Voice Generation', items: [
    { to: '/tts', label: 'Text to Speech', icon: Speech },
    { to: '/voice-design', label: 'Voice Design', icon: Palette },
    { to: '/voice-cloning', label: 'Voice Cloning', icon: Mic2 },
    { to: '/voice-changer', label: 'Voice Changer', icon: Wand2 },
    { to: '/speech-to-speech', label: 'Speech to Speech', icon: Repeat },
    { to: '/voices', label: 'Voice Library', icon: Library },
  ] },
  { title: 'Audio Intelligence', items: [
    { to: '/stt', label: 'Speech to Text', icon: AudioLines },
    { to: '/isolation', label: 'Audio Isolation', icon: Waves },
    { to: '/enhance', label: 'Audio Enhancement', icon: Sparkles },
    { to: '/sfx', label: 'Sound Effects', icon: SpeakerIcon },
    { to: '/editor', label: 'Audio Editor', icon: Scissors },
  ] },
  { title: 'Video & Dubbing', items: [
    { to: '/dubbing', label: 'Dubbing Studio', icon: Clapperboard },
    { to: '/video-translation', label: 'Video Translation', icon: Languages },
    { to: '/subtitles', label: 'Subtitle Generator', icon: Captions },
    { to: '/speakers', label: 'Speaker Detection', icon: Users },
  ] },
  { title: 'Conversational AI', items: [
    { to: '/agents', label: 'Voice Agents', icon: Bot },
    { to: '/agents/builder', label: 'Agent Builder', icon: Workflow },
    { to: '/conversations', label: 'Conversation History', icon: MessagesSquare },
    { to: '/agents/test', label: 'Agent Testing', icon: FlaskConical },
  ] },
  { title: 'Developer Tools', items: [
    { to: '/api-playground', label: 'API Playground', icon: Code2 },
    { to: '/api-docs', label: 'API Documentation', icon: BookOpen },
    { to: '/models', label: 'Model Manager', icon: Boxes },
    { to: '/system', label: 'System Monitor', icon: Gauge },
  ] },
  { title: 'Workspace', items: [
    { to: '/projects', label: 'Projects', icon: Folder },
    { to: '/files', label: 'Files', icon: FileAudio },
    { to: '/settings', label: 'Settings', icon: Settings },
  ] },
]

function readCollapsed() {
  try { return localStorage.getItem('em.sidebar') === '1' } catch { return false }
}

export function AppShell() {
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const [mobileOpen, setMobileOpen] = useState(false)
  const loc = useLocation()
  useEffect(() => setMobileOpen(false), [loc.pathname])
  useEffect(() => { try { localStorage.setItem('em.sidebar', collapsed ? '1' : '0') } catch { /* ignore */ } }, [collapsed])

  return (
    <div className="flex h-full">
      {mobileOpen && <div className="fixed inset-0 z-30 bg-black/50 lg:hidden" onClick={() => setMobileOpen(false)} />}
      <aside className={clsx(
        'fixed lg:static z-40 inset-y-0 left-0 flex flex-col border-r border-line bg-panel transition-[width,transform] duration-200',
        collapsed ? 'lg:w-[64px]' : 'lg:w-[248px]', 'w-[248px]',
        mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0',
      )}>
        <div className={clsx('h-14 flex items-center border-b border-line shrink-0', collapsed ? 'lg:justify-center px-4 lg:px-0' : 'px-4 justify-between')}>
          <NavLink to="/" aria-label="EchoMind home"><Logo collapsed={collapsed && !mobileOpen} /></NavLink>
          <button aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed((c) => !c)}
            className={clsx('hidden lg:grid size-7 place-items-center rounded-md text-faint hover:text-fg hover:bg-hover', collapsed && 'lg:hidden')}>
            <ChevronsLeft className="size-4" />
          </button>
        </div>
        <nav className="flex-1 overflow-y-auto py-3 px-2.5" aria-label="Main">
          {NAV.map((sec) => (
            <div key={sec.title} className="mb-4">
              {!(collapsed && !mobileOpen) && <p className="px-2.5 mb-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-faint">{sec.title}</p>}
              {sec.items.map((it) => (
                <NavLink key={it.to} to={it.to} end title={collapsed ? it.label : undefined}
                  className={({ isActive }) => clsx(
                    'flex items-center gap-2.5 rounded-lg text-[13.5px] transition-colors h-8',
                    collapsed && !mobileOpen ? 'justify-center px-0' : 'px-2.5',
                    isActive ? 'bg-hover text-fg font-medium' : 'text-muted hover:text-fg hover:bg-hover/60',
                  )}>
                  {({ isActive }) => (<>
                    <it.icon className={clsx('size-4 shrink-0', isActive && 'text-accent')} strokeWidth={1.75} />
                    {!(collapsed && !mobileOpen) && <span className="truncate">{it.label}</span>}
                  </>)}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        {collapsed && (
          <button aria-label="Expand sidebar" onClick={() => setCollapsed(false)} className="hidden lg:grid h-10 place-items-center border-t border-line text-faint hover:text-fg">
            <ChevronsRight className="size-4" />
          </button>
        )}
        {!collapsed && <SidebarStatus />}
      </aside>
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="lg:hidden h-14 flex items-center gap-3 px-4 border-b border-line bg-panel">
          <button aria-label="Open navigation" onClick={() => setMobileOpen(true)} className="text-muted hover:text-fg">
            <ChevronsRight className="size-5" />
          </button>
          <Logo />
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-[1280px] px-4 sm:px-8 py-7 animate-fade-in" key={loc.pathname}>
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}

function SidebarStatus() {
  const { data, error } = usePoll<SystemStats>('/api/system/stats', 5000)
  return (
    <div className="border-t border-line px-4 py-3 text-[11.5px] space-y-1.5">
      <div className="flex items-center gap-2">
        <span className={clsx('size-1.5 rounded-full', error ? 'bg-danger' : data ? 'bg-ok' : 'bg-warn')} />
        <span className="text-muted">{error ? 'Backend offline' : data ? `Local engine · v${data.version}` : 'Connecting…'}</span>
      </div>
      {data?.gpu && (
        <div className="flex justify-between text-faint">
          <span className="truncate">{data.gpu.name.replace('NVIDIA GeForce ', '')}</span>
          <span className="tabular-nums">{(data.gpu.vram_used / 1024 ** 3).toFixed(1)}/{(data.gpu.vram_total / 1024 ** 3).toFixed(1)} GB</span>
        </div>
      )}
    </div>
  )
}

export function Section({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="mb-8">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}
