#!/usr/bin/env bash
# The two frontends are built apart and share no package, so these files exist in both.
# Change one, copy it to the other app. Names each file that differs.
set -u
cd "$(dirname "$0")/.." || exit 1

failed=0
while read -r file; do
  if ! cmp "chat-frontend/src/$file" "workflow-builder-frontend/src/$file"; then
    failed=1
  fi
done <<'FILES'
../public/theme.js
__tests__/MessageExport.test.tsx
__tests__/VoiceRecorder.test.tsx
__tests__/approvalRow.ts
__tests__/approvalText.test.ts
__tests__/askForRun.test.ts
__tests__/attachmentBar.test.tsx
__tests__/changePassword.test.ts
__tests__/dialogFocus.test.tsx
__tests__/expiredSignIn.test.ts
__tests__/formatApiErrorMessage.test.ts
__tests__/lastEvents.test.ts
__tests__/modelVideo.test.tsx
__tests__/pagePolicy.test.ts
__tests__/runAnswers.ts
__tests__/sanitizeRedirect.test.ts
__tests__/signInAgain.test.tsx
__tests__/sse.test.ts
__tests__/storedPicture.test.tsx
__tests__/theme.test.ts
__tests__/themeChoice.test.tsx
__tests__/traces.ts
__tests__/unsentStops.test.tsx
__tests__/waitForReviewer.test.ts
api/askForRun.ts
api/client.ts
api/export.ts
api/sse.ts
api/storedFile.ts
api/untilReached.ts
api/waitForReviewer.ts
components/auth/AuthGuard.tsx
components/auth/AuthLayout.tsx
components/shared/ActionArguments.tsx
components/shared/ActionReview.tsx
components/shared/Button.tsx
components/shared/CopyField.tsx
components/shared/LostConnection.tsx
components/shared/MessageExportMenu.tsx
components/shared/Modal.tsx
components/shared/ModelImage.tsx
components/shared/ModelVideo.tsx
components/shared/PlanProgress.tsx
components/shared/Pop.tsx
components/shared/RunStatus.tsx
components/shared/RunTimer.tsx
components/shared/ShownLink.tsx
components/shared/ThemeToggle.tsx
components/shared/Toast.tsx
components/shared/UnsentStops.tsx
components/shared/VoiceRecorder.tsx
components/shared/WaitingForReviewer.tsx
components/shared/askFirst.tsx
hooks/useDialog.ts
hooks/useFocusAfterQuestion.ts
hooks/useFocusIfLost.ts
hooks/useKeptText.ts
hooks/usePicture.ts
hooks/useSteady.ts
hooks/useStop.ts
hooks/useWaitsForPlace.ts
pages/ForgotPasswordPage.tsx
pages/ResetPasswordPage.tsx
pages/SignInPage.tsx
stores/signIn.ts
stores/unsentStops.ts
theme/exit.ts
theme/preset.js
theme/theme.css
theme/theme.ts
utils/actionReview.ts
utils/approvalText.ts
utils/closedQuestion.ts
utils/downloadStoredFile.ts
utils/failedRequest.ts
utils/filesAfter.ts
utils/firstPress.ts
utils/formatApiErrorMessage.ts
utils/requestId.ts
utils/runProgress.ts
utils/runQuestions.ts
utils/runtimeConfig.ts
utils/sanitizeRedirect.ts
utils/signInEnd.ts
utils/stopOutcome.ts
utils/visibleText.ts
FILES

if [ "$failed" -ne 0 ]; then
  echo "A file that both frontends share is not the same in both. Copy the right one to the other app." >&2
fi
exit "$failed"
