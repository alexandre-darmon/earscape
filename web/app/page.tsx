import { notFound } from "next/navigation";

/** There is no public home page: the player only opens from a private test link (/test/<token>). */
export default function Home(): never {
  notFound();
}
