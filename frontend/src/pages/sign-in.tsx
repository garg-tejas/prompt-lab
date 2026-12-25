import { SignIn } from "@clerk/clerk-react";
import { clerkAppearance } from "@/lib/clerk-appearance";

export function SignInPage() {
  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] items-center justify-center px-4">
      <SignIn
        routing="path"
        path="/sign-in"
        signUpUrl="/sign-up"
        appearance={clerkAppearance}
      />
    </div>
  );
}
