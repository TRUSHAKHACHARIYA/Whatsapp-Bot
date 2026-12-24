import { redirect } from "next/navigation";

// The app layout sends anyone who is not signed in on to /login.
export default function Home() {
  redirect("/dashboard");
}
