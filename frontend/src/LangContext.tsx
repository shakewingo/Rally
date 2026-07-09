import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'

export type Lang = 'en' | 'zh'

const STORAGE_KEY = 'rally-lang'

const LangCtx = createContext<{ lang: Lang; toggleLang: () => void }>({
  lang: 'en',
  toggleLang: () => {},
})

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLang] = useState<Lang>(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY)
      return stored === 'zh' ? 'zh' : 'en'
    } catch {
      return 'en'
    }
  })

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, lang)
    } catch { /* ignore */ }
  }, [lang])

  const toggleLang = useCallback(() => {
    setLang((prev) => (prev === 'en' ? 'zh' : 'en'))
  }, [])

  return <LangCtx.Provider value={{ lang, toggleLang }}>{children}</LangCtx.Provider>
}

export function useLang() {
  return useContext(LangCtx)
}