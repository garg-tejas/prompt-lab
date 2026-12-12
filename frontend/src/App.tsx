import { Suspense, lazy } from "react";
import { Routes, Route } from "react-router-dom";
import { useAuth } from "@clerk/clerk-react";
import { Shell } from "@/components/shell";
import { useApiAuth } from "@/hooks/useApiAuth";
import { NoticeHost } from "@/components/notice";
import { SignInPage } from "@/pages/sign-in";
import { SignUpPage } from "@/pages/sign-up";

const PromptListPage = lazy(() => import("@/pages/prompts/list").then((m) => ({ default: m.PromptListPage })));
const PromptDetailPage = lazy(() => import("@/pages/prompts/detail").then((m) => ({ default: m.PromptDetailPage })));
const EvalWizardPage = lazy(() => import("@/pages/eval/wizard").then((m) => ({ default: m.EvalWizardPage })));
const EvalHistoryPage = lazy(() => import("@/pages/eval/history").then((m) => ({ default: m.EvalHistoryPage })));
const EvalDetailPage = lazy(() => import("@/pages/eval/detail").then((m) => ({ default: m.EvalDetailPage })));
const ABTestListPage = lazy(() => import("@/pages/ab-tests/list").then((m) => ({ default: m.ABTestListPage })));
const ABTestCreatePage = lazy(() => import("@/pages/ab-tests/create").then((m) => ({ default: m.ABTestCreatePage })));
const ABTestDetailPage = lazy(() => import("@/pages/ab-tests/detail").then((m) => ({ default: m.ABTestDetailPage })));
const DatasetListPage = lazy(() => import("@/pages/datasets/list").then((m) => ({ default: m.DatasetListPage })));
const DatasetDetailPage = lazy(() => import("@/pages/datasets/detail").then((m) => ({ default: m.DatasetDetailPage })));
const DatasetUploadPage = lazy(() => import("@/pages/datasets/upload").then((m) => ({ default: m.DatasetUploadPage })));
const DatasetSyntheticPage = lazy(() => import("@/pages/datasets/synthetic").then((m) => ({ default: m.DatasetSyntheticPage })));
const ModelListPage = lazy(() => import("@/pages/models/list").then((m) => ({ default: m.ModelListPage })));
const ModelCreatePage = lazy(() => import("@/pages/models/create").then((m) => ({ default: m.ModelCreatePage })));
const TrendsPage = lazy(() => import("@/pages/analytics/trends").then((m) => ({ default: m.TrendsPage })));
const RunComparisonPage = lazy(() => import("@/pages/analytics/compare").then((m) => ({ default: m.RunComparisonPage })));
const ConnectPage = lazy(() => import("@/pages/connect").then((m) => ({ default: m.ConnectPage })));

function App() {
  const { isLoaded } = useAuth();
  useApiAuth();

  if (!isLoaded) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background">
        <div className="font-mono text-sm text-muted-foreground animate-pulse">
          Loading PromptLab...
        </div>
      </div>
    );
  }

  return (
    <Suspense
      fallback={
        <div className="flex h-screen w-screen items-center justify-center bg-background">
          <div className="font-mono text-sm text-muted-foreground animate-pulse">
            Loading...
          </div>
        </div>
      }
    >
      <NoticeHost />
      <Routes>
        <Route path="/sign-in/*" element={<SignInPage />} />
        <Route path="/sign-up/*" element={<SignUpPage />} />
        <Route path="/*" element={<Shell />}>
          <Route index element={<PromptListPage />} />
          <Route path="prompts/:id" element={<PromptDetailPage />} />
          <Route path="runs" element={<EvalHistoryPage />} />
          <Route path="runs/new" element={<EvalWizardPage />} />
          <Route path="runs/:id" element={<EvalDetailPage />} />
          <Route path="ab-tests" element={<ABTestListPage />} />
          <Route path="ab-tests/new" element={<ABTestCreatePage />} />
          <Route path="ab-tests/:id" element={<ABTestDetailPage />} />
          <Route path="datasets" element={<DatasetListPage />} />
          <Route path="datasets/:id" element={<DatasetDetailPage />} />
          <Route path="datasets/upload" element={<DatasetUploadPage />} />
          <Route path="datasets/synthetic" element={<DatasetSyntheticPage />} />
          <Route path="models" element={<ModelListPage />} />
          <Route path="models/new" element={<ModelCreatePage />} />
          <Route path="trends/:promptId" element={<TrendsPage />} />
          <Route path="compare" element={<RunComparisonPage />} />
          <Route path="connect" element={<ConnectPage />} />
        </Route>
      </Routes>
    </Suspense>
  );
}

export default App;
