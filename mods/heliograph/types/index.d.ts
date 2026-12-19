// The Heliograph mod's contract: what `helio inbox --json` and `helio wait --json` print, as the mod reads it, and the
// values it keeps in $.state. Fields the mod does not draw are left out; helio prints more.

export type HelioMessage = {
  id: string
  time: string
  from: string
  to: string
  kind: string
  urgency: string
  subject: string
  body: string
  body_cut: boolean
  state?: 'open' | 'taken' | 'done' | 'refused' | null // a job's; a message has none
  taker?: string | null
  session?: string | null // the taker's
  damaged?: boolean
  overdue: boolean
  silent: boolean
  stale: boolean
  receipt?: string // helio wait alone: what helio given takes for exactly this row, <id>@<opening>
}

export type HelioReply = {
  messages: HelioMessage[]
  held: number // rows left out by the inbox's limits
  error?: string
}

export type HelioView = {
  at: string
  reply: HelioReply
  session: string // the one this window's helio runs as
  all: boolean // every row was asked for
}

export type HelioStart = { pid: string; since: string }

declare module 'claude-code' {
  interface PluginState {
    heliograph: {
      view: Shaped<HelioView | null>
      trouble: Shaped<string>
      waking: Shaped<string>
      open: Shaped<string>
      draft: Shaped<string>
      note: Shaped<string>
      whole: Shaped<HelioMessage | null>
      start: Shaped<HelioStart | null>
    }
  }
}
