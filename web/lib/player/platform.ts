/**
 * Platform category of a session (PRD 14.8: ios, android or desktop), read from the user agent on
 * the device. Only the category is sent to the server: never the user agent itself (PRD 14.8, 17.4).
 */

import type { Platform } from "@/lib/server/contract";

/**
 * iPadOS 13 and later present themselves as a Mac: a "Macintosh" user agent with a touch screen
 * (`navigator.maxTouchPoints` above 1) is an iPad.
 */
export function platformFromUserAgent(userAgent: string, maxTouchPoints = 0): Platform {
  if (/android/i.test(userAgent)) return "android";
  if (/iphone|ipad|ipod/i.test(userAgent)) return "ios";
  if (/macintosh/i.test(userAgent) && maxTouchPoints > 1) return "ios";
  return "desktop";
}
