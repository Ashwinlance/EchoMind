import { lazy, Suspense } from 'react'
import { createBrowserRouter, Link, RouterProvider } from 'react-router-dom'
import { AppShell } from './components/shell'
import { ToastProvider } from './components/toast'
import { Button, EmptyState, Spinner } from './components/ui'
import { Compass } from 'lucide-react'

const L = <T extends Record<string, unknown>>(f: () => Promise<T>, name: keyof T) =>
  lazy(async () => ({ default: (await f())[name] as React.ComponentType }))

const Dashboard = L(() => import('./pages/Home'), 'Dashboard')
const Activity = L(() => import('./pages/Home'), 'Activity')
const RecentProjects = L(() => import('./pages/Home'), 'RecentProjects')
const TextToSpeech = lazy(() => import('./pages/TextToSpeech'))
const VoiceDesign = lazy(() => import('./pages/VoiceDesign'))
const VoiceCloning = lazy(() => import('./pages/VoiceCloning'))
const VoiceChanger = lazy(() => import('./pages/VoiceChanger'))
const SpeechToSpeech = lazy(() => import('./pages/SpeechToSpeech'))
const VoiceLibrary = lazy(() => import('./pages/VoiceLibrary'))
const SpeechToText = lazy(() => import('./pages/SpeechToText'))
const AudioIsolation = L(() => import('./pages/AudioTools'), 'AudioIsolation')
const AudioEnhancement = L(() => import('./pages/AudioTools'), 'AudioEnhancement')
const SoundEffects = lazy(() => import('./pages/SoundEffects'))
const AudioEditor = lazy(() => import('./pages/AudioEditor'))
const DubbingStudio = L(() => import('./pages/Dubbing'), 'DubbingStudio')
const VideoTranslation = L(() => import('./pages/Dubbing'), 'VideoTranslation')
const SubtitleGenerator = L(() => import('./pages/Dubbing'), 'SubtitleGenerator')
const SpeakerDetection = L(() => import('./pages/Dubbing'), 'SpeakerDetection')
const AgentsList = L(() => import('./pages/Agents'), 'AgentsList')
const AgentBuilder = L(() => import('./pages/Agents'), 'AgentBuilder')
const ConversationHistory = L(() => import('./pages/Agents'), 'ConversationHistory')
const AgentTesting = L(() => import('./pages/Agents'), 'AgentTesting')
const ApiPlayground = L(() => import('./pages/DevTools'), 'ApiPlayground')
const ApiDocs = L(() => import('./pages/DevTools'), 'ApiDocs')
const ModelManager = L(() => import('./pages/DevTools'), 'ModelManager')
const SystemMonitor = L(() => import('./pages/DevTools'), 'SystemMonitor')
const Projects = L(() => import('./pages/Workspace'), 'Projects')
const ProjectDetail = L(() => import('./pages/Workspace'), 'ProjectDetail')
const Files = L(() => import('./pages/Workspace'), 'Files')
const Settings = L(() => import('./pages/Workspace'), 'Settings')

function NotFound() {
  return <EmptyState icon={<Compass className="size-5" />} title="Page not found" action={<Link to="/"><Button variant="primary">Back to dashboard</Button></Link>} />
}

const page = (C: React.ComponentType) => (
  <Suspense fallback={<div className="py-24 grid place-items-center"><Spinner className="size-5" /></div>}><C /></Suspense>
)

export const routes = [
  { path: '/', element: page(Dashboard) },
  { path: '/recent', element: page(RecentProjects) },
  { path: '/activity', element: page(Activity) },
  { path: '/tts', element: page(TextToSpeech) },
  { path: '/voice-design', element: page(VoiceDesign) },
  { path: '/voice-cloning', element: page(VoiceCloning) },
  { path: '/voice-changer', element: page(VoiceChanger) },
  { path: '/speech-to-speech', element: page(SpeechToSpeech) },
  { path: '/voices', element: page(VoiceLibrary) },
  { path: '/stt', element: page(SpeechToText) },
  { path: '/isolation', element: page(AudioIsolation) },
  { path: '/enhance', element: page(AudioEnhancement) },
  { path: '/sfx', element: page(SoundEffects) },
  { path: '/editor', element: page(AudioEditor) },
  { path: '/dubbing', element: page(DubbingStudio) },
  { path: '/video-translation', element: page(VideoTranslation) },
  { path: '/subtitles', element: page(SubtitleGenerator) },
  { path: '/speakers', element: page(SpeakerDetection) },
  { path: '/agents', element: page(AgentsList) },
  { path: '/agents/builder', element: page(AgentBuilder) },
  { path: '/conversations', element: page(ConversationHistory) },
  { path: '/agents/test', element: page(AgentTesting) },
  { path: '/api-playground', element: page(ApiPlayground) },
  { path: '/api-docs', element: page(ApiDocs) },
  { path: '/models', element: page(ModelManager) },
  { path: '/system', element: page(SystemMonitor) },
  { path: '/projects', element: page(Projects) },
  { path: '/projects/:id', element: page(ProjectDetail) },
  { path: '/files', element: page(Files) },
  { path: '/settings', element: page(Settings) },
  { path: '*', element: <NotFound /> },
]

const router = createBrowserRouter([{ element: <AppShell />, children: routes }])

export default function App() {
  return <ToastProvider><RouterProvider router={router} /></ToastProvider>
}
