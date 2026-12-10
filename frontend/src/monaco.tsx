import { useEffect, useRef } from 'react'
import { Editor, loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'
import 'monaco-editor/esm/vs/language/json/monaco.contribution'
import 'monaco-editor/esm/vs/editor/contrib/folding/browser/folding'
import 'monaco-editor/esm/vs/editor/contrib/find/browser/findController'
import CoreWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'
import JsonWorker from 'monaco-editor/esm/vs/language/json/json.worker?worker'

self.MonacoEnvironment = {
  getWorker(_id, label) {
    return label === 'json' ? new JsonWorker() : new CoreWorker()
  },
}
loader.config({ monaco })

const common = {
  readOnly: true,
  automaticLayout: true,
  minimap: { enabled: false },
  scrollBeyondLastLine: false,
  fontFamily: "'SF Mono', ui-monospace, monospace",
  fontSize: 12,
  lineHeight: 19,
  padding: { top: 10, bottom: 10 },
  bracketPairColorization: { enabled: true },
  folding: true,
  wordWrap: 'off' as const,
  accessibilitySupport: 'auto' as const,
  renderLineHighlight: 'none' as const,
}

export function JsonEditor({ value, dark, height = 360 }: { value: string; dark: boolean; height?: number }) {
  return <Editor height={height} language="json" value={value} theme={dark ? 'vs-dark' : 'vs'} options={common}/>
}

export function ContextDiffEditor({ before, after, dark }: { before: string; after: string; dark: boolean }) {
  const container = useRef<HTMLDivElement>(null)
  const models = useRef<monaco.editor.IDiffEditorModel | null>(null)

  useEffect(() => {
    if (!container.current) return
    const original = monaco.editor.createModel('', 'json')
    const modified = monaco.editor.createModel('', 'json')
    const editor = monaco.editor.createDiffEditor(container.current, {
      ...common, renderSideBySide: true, useInlineViewWhenSpaceIsLimited: false, originalEditable: false,
    })
    models.current = { original, modified }
    editor.setModel(models.current)
    return () => {
      editor.setModel(null)
      editor.dispose()
      original.dispose()
      modified.dispose()
      models.current = null
    }
  }, [])

  useEffect(() => {
    models.current?.original.setValue(before)
    models.current?.modified.setValue(after)
  }, [before, after])

  useEffect(() => {
    monaco.editor.setTheme(dark ? 'vs-dark' : 'vs')
  }, [dark])

  return <div ref={container} aria-label="Side-by-side context comparison" style={{ width: '100%', height: 390 }}/>
}
