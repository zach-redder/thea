// The accounts THEA can use today. `name` is the thea.integrations row; add new connectors here.

type Provider = { label: string; signInUrl: string; keys: string }

/** Accounts connected by signing in. Each returns to /settings/<key>. */
export const PROVIDERS: Record<string, Provider> = {
  google: {
    label: 'Google',
    signInUrl: 'https://accounts.google.com/',
    keys: 'GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET',
  },
  microsoft: {
    label: 'Microsoft',
    signInUrl: 'https://login.microsoftonline.com/',
    keys: 'MICROSOFT_CLIENT_ID and MICROSOFT_CLIENT_SECRET',
  },
  spotify: {
    label: 'Spotify',
    signInUrl: 'https://accounts.spotify.com/',
    keys: 'SPOTIFY_CLIENT_ID',
  },
  twitch: {
    label: 'Twitch',
    signInUrl: 'https://id.twitch.tv/',
    keys: 'TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET',
  },
  plaid: {
    label: 'Your bank',
    signInUrl: 'https://secure.plaid.com/',
    keys: 'PLAID_CLIENT_ID and PLAID_SECRET',
  },
}

export type Account = {
  name: string
  label: string
  about: string
  /** Set for accounts with a sign-in; the rest use a key from .env. */
  provider?: string
  /** What to add to .env, for accounts without a sign-in. */
  keys?: string
}

export const ACCOUNT_GROUPS: { title: string; accounts: Account[] }[] = [
  {
    title: 'Your day',
    accounts: [
      {
        name: 'google_calendar',
        label: 'Google Calendar',
        about: 'Knows your schedule. Adds events after you approve them.',
        provider: 'google',
      },
      {
        name: 'gmail',
        label: 'Gmail',
        about: 'Finds and reads email, tracks packages. Drafts and sends after you approve.',
        provider: 'google',
      },
      {
        name: 'google_contacts',
        label: 'Google Contacts',
        about: 'Knows who you mean by a first name.',
        provider: 'google',
      },
      {
        name: 'outlook',
        label: 'Outlook',
        about: 'Reads your Outlook mail and calendar. Sends after you approve.',
        provider: 'microsoft',
      },
      {
        name: 'google_maps',
        label: 'Google Maps',
        about: 'Travel times with live traffic.',
        keys: 'GOOGLE_MAPS_API_KEY',
      },
    ],
  },
  {
    title: 'Health',
    accounts: [
      {
        name: 'garmin',
        label: 'Garmin watch',
        about: 'Your runs, steps, sleep and heart rate.',
        keys: 'GARMIN_API_KEY',
      },
    ],
  },
  {
    title: 'Knowledge',
    accounts: [
      {
        name: 'brave_search',
        label: 'Web search',
        about: 'Looks things up when it needs current facts.',
        keys: 'BRAVE_SEARCH_API_KEY',
      },
      {
        name: 'google_drive',
        label: 'Google Drive',
        about: 'Finds and reads your files. Creates docs after you approve.',
        provider: 'google',
      },
      {
        name: 'notion',
        label: 'Notion',
        about: 'Reads the pages you share with it. Creates pages after you approve.',
        keys: 'NOTION_TOKEN',
      },
    ],
  },
  {
    title: 'Your projects',
    accounts: [
      {
        name: 'github',
        label: 'GitHub',
        about: 'Watches your pull requests, builds and reviews.',
        keys: 'GITHUB_TOKEN',
      },
      {
        name: 'vercel',
        label: 'Vercel',
        about: 'Notices when a production deploy fails.',
        keys: 'VERCEL_TOKEN',
      },
      {
        name: 'render',
        label: 'Render',
        about: 'Notices when a deploy fails.',
        keys: 'RENDER_API_KEY',
      },
      {
        name: 'supabase',
        label: 'Supabase',
        about: 'Notices when a project is unhealthy.',
        keys: 'SUPABASE_ACCESS_TOKEN',
      },
    ],
  },
  {
    title: 'Home and money',
    accounts: [
      {
        name: 'home_assistant',
        label: 'Home Assistant',
        about: 'Sees and controls your devices.',
        keys: 'HOME_ASSISTANT_URL and HOME_ASSISTANT_TOKEN',
      },
      {
        name: 'plaid',
        label: 'Bank accounts',
        about: 'Reads balances and spending when you ask. Can’t move money.',
        provider: 'plaid',
      },
    ],
  },
  {
    title: 'Play',
    accounts: [
      {
        name: 'spotify',
        label: 'Spotify',
        about: 'Plays and controls your music. Needs Spotify Premium.',
        provider: 'spotify',
      },
      {
        name: 'youtube',
        label: 'YouTube',
        about: 'Your channel’s numbers and latest videos.',
        provider: 'google',
      },
      {
        name: 'twitch',
        label: 'Twitch',
        about: 'Who you follow that’s live.',
        provider: 'twitch',
      },
      {
        name: 'discord',
        label: 'Discord',
        about: 'Reads channels its bot is in. Posts after you approve.',
        keys: 'DISCORD_BOT_TOKEN',
      },
      {
        name: 'steam',
        label: 'Steam',
        about: 'What you’re playing and which friends are on.',
        keys: 'STEAM_API_KEY and STEAM_ID',
      },
    ],
  },
]

export function accountLabel(name: string): string {
  for (const { accounts } of ACCOUNT_GROUPS) {
    const found = accounts.find((a) => a.name === name)
    if (found) return found.label
  }
  return name
}
