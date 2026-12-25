import { SignUp } from "@clerk/clerk-react";
import { clerkAppearance } from "@/lib/clerk-appearance";

export function SignUpPage() {
  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] items-center justify-center px-4">
      <SignUp
        routing="path"
        path="/sign-up"
        signInUrl="/sign-in"
        appearance={clerkAppearance}
      />
    </div>
  );
}
