import { ClerkProvider, SignedIn, UserButton } from '@clerk/nextjs'
import AppNav from '@/components/AppNav'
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
        {/* In demo mode each page header shows a "Demo" badge instead of the user menu. */}
        {!DEMO_MODE && (
          <SignedIn>
            <UserButton />
          </SignedIn>
        )}
        <AppNav />
        {children}
      </body>
    </html>
  )
  // Without a Clerk key the site runs in demo mode, with no sign-in (lib/auth.tsx).
  return DEMO_MODE ? page : <ClerkProvider>{page}</ClerkProvider>
}
