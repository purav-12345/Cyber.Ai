import { clerkMiddleware, createRouteMatcher } from '@clerk/nextjs/server'

// Marketing, auth and vendor questionnaire pages stay public; everything else requires sign-in.
const isPublicRoute = createRouteMatcher(['/', '/main(.*)', '/sign-in(.*)', '/sign-up(.*)', '/vendor-portal(.*)'])

export default clerkMiddleware((auth, request) => {
  if (!isPublicRoute(request)) {
    auth().protect()
  }
})

export const config = {
  matcher: [
    // Skip Next.js internals and all static files, unless found in search params
    '/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)',
    // Always run for API routes
    '/(api|trpc)(.*)',
  ],
}
