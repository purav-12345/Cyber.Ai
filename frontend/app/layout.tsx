import { ClerkProvider, SignedIn, UserButton } from '@clerk/nextjs'
import { DemoUserButton } from '@/lib/auth'
import { DEMO_MODE } from '@/lib/config'
import './globals.css'

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const page = (
    <html lang="en">
      <body>
        {DEMO_MODE ? (
          <DemoUserButton />
        ) : (
          <SignedIn>
            <UserButton />
          </SignedIn>
        )}
        {children}
      </body>
    </html>
  )
  // Without a Clerk key the site runs in demo mode, with no sign-in (lib/auth.tsx).
  return DEMO_MODE ? page : <ClerkProvider>{page}</ClerkProvider>
}
