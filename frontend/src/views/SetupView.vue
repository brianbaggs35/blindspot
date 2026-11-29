<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { describe } from "../api/client";
import AuthCard from "../components/AuthCard.vue";
import PasswordField from "../components/PasswordField.vue";
import PasswordRules from "../components/PasswordRules.vue";
import { allMet, passwordRules } from "../passwords";
import {
  askIssue,
  checkCode,
  looksLikeEmail,
  secureAddress,
  startIssue,
  type HttpsChoice,
  type SetupOptions,
} from "../setup";
import { useJobFollower } from "../setup-follow";
import { useAuthStore } from "../stores/auth";
import HttpsStep from "./setup/HttpsStep.vue";
import JobProgress from "./setup/JobProgress.vue";

// The first-run wizard: the setup code, the first administrator, the HTTPS certificate and a
// review. Nothing is created until the last step, so leaving half way changes nothing. Once the
// administrator exists the server closes every setup route for good (they answer 404), and the
// router sends anyone who opens /setup to sign in.
const auth = useAuthStore();
const router = useRouter();

const STEPS = ["Setup code", "Your account", "HTTPS", "Finish"] as const;
const step = ref(0);
const busy = ref(false);
const failure = ref("");

const code = ref("");
const options = ref<SetupOptions | null>(null);
const httpsPort = ref(443);
const displayName = ref("");
const username = ref("");
const email = ref("");
const password = ref("");
const confirmation = ref("");
const https = ref<HttpsChoice>({
  mode: "self-signed",
  host: "",
  provider: "ionos",
  verified: false,
});

// After the administrator is made: getting the certificate, if one was asked for.
const phase = ref<"wizard" | "certificate">("wizard");
const { job, failure: followFailure, follow } = useJobFollower();

const mismatch = computed(() =>
  confirmation.value !== "" && confirmation.value !== password.value
    ? "The two passwords are different."
    : "",
);
const emailProblem = computed(() =>
  email.value === "" || looksLikeEmail(email.value) ? "" : "Use an address like name@example.com.",
);
const accountReady = computed(
  () =>
    username.value.trim() !== "" &&
    email.value.trim() !== "" &&
    emailProblem.value === "" &&
    allMet(passwordRules(password.value, username.value)) &&
    confirmation.value === password.value,
);
const httpsReady = computed(() => https.value.mode === "self-signed" || https.value.verified);
const address = computed(() => secureAddress(https.value.host, httpsPort.value));

async function checkTheCode(): Promise<void> {
  failure.value = "";
  busy.value = true;
  try {
    const found = await checkCode(code.value);
    options.value = found;
    httpsPort.value = found.https_port;
    https.value = { ...https.value, host: found.host };
    step.value = 1;
  } catch (error) {
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}

function go(to: number): void {
  failure.value = "";
  step.value = to;
}

async function requestCertificate(): Promise<void> {
  followFailure.value = "";
  try {
    follow(await startIssue(https.value.host, https.value.provider), askIssue);
  } catch (error) {
    followFailure.value = describe(error);
  }
}

async function finish(): Promise<void> {
  failure.value = "";
  busy.value = true;
  try {
    await auth.setup({
      setup_code: code.value,
      username: username.value,
      display_name: displayName.value,
      email: email.value.trim(),
      password: password.value,
    });
  } catch (error) {
    failure.value = describe(error);
    busy.value = false;
    return;
  }
  busy.value = false;
  if (https.value.mode === "self-signed") {
    await router.push("/");
    return;
  }
  phase.value = "certificate";
  await requestCertificate();
}
</script>

<template>
  <AuthCard
    title="Set up Blindspot"
    subtitle="Create the first administrator and choose how HTTPS works. There are no default passwords."
    wide
  >
    <div v-if="phase === 'wizard'">
      <ol class="bs-wizard-steps text-body-2 mb-4" aria-label="Setup steps">
        <li
          v-for="(name, index) in STEPS"
          :key="name"
          :aria-current="index === step ? 'step' : undefined"
          :class="{ 'bs-wizard-current': index === step, 'bs-wizard-done': index < step }"
        >
          {{ index + 1 }}. {{ name }}
        </li>
      </ol>
      <v-alert v-if="failure" type="error" variant="tonal" class="mb-4" role="alert">
        {{ failure }}
      </v-alert>

      <v-form v-if="step === 0" @submit.prevent="checkTheCode">
        <v-card variant="tonal" color="info" class="pa-3 mb-4 text-body-2">
          The setup code was printed in the container's log when it started. Run
          <code>docker logs blindspot</code> and look for “setup_required”.
        </v-card>
        <v-text-field
          v-model="code"
          label="Setup code"
          autocomplete="off"
          autocapitalize="characters"
          spellcheck="false"
          class="mono"
          required
        />
        <v-btn type="submit" color="primary" size="large" :loading="busy" :disabled="code === ''">
          Continue
        </v-btn>
      </v-form>

      <v-form v-else-if="step === 1" @submit.prevent="go(2)">
        <v-text-field v-model="displayName" label="Name" autocomplete="name" />
        <v-text-field
          v-model="username"
          label="Username"
          hint="Lowercase letters, numbers, dots, dashes and underscores"
          autocomplete="username"
          autocapitalize="none"
          spellcheck="false"
          required
        />
        <v-text-field
          v-model="email"
          label="Email"
          type="email"
          hint="Let's Encrypt writes here about your certificate"
          :error-messages="emailProblem"
          autocomplete="email"
          required
        />
        <PasswordField v-model="password" label="Password" purpose="new" />
        <PasswordRules :password="password" :username="username" />
        <PasswordField
          v-model="confirmation"
          label="Type the password again"
          purpose="new"
          :error-messages="mismatch"
          class="mt-4"
        />
        <div class="d-flex ga-2 mt-2">
          <v-btn variant="text" @click="go(0)">Back</v-btn>
          <v-btn type="submit" color="primary" size="large" :disabled="!accountReady">
            Continue
          </v-btn>
        </div>
      </v-form>

      <div v-else-if="step === 2 && options">
        <HttpsStep v-model="https" :options="options" :code="code" :email="email.trim()" />
        <div class="d-flex ga-2 mt-4">
          <v-btn variant="text" @click="go(1)">Back</v-btn>
          <v-btn color="primary" size="large" :disabled="!httpsReady" @click="go(3)">
            Continue
          </v-btn>
        </div>
        <p v-if="https.mode === 'letsencrypt' && !https.verified" class="text-body-2 mt-2">
          Test the keys first, so the real request does not fail after you are set up.
        </p>
      </div>

      <div v-else-if="step === 3">
        <h2 class="text-h6 mb-2">Check and finish</h2>
        <dl class="bs-review text-body-2">
          <dt>Name</dt>
          <dd>{{ displayName || username }}</dd>
          <dt>Username</dt>
          <dd>{{ username }}</dd>
          <dt>Email</dt>
          <dd>{{ email }}</dd>
          <dt>HTTPS</dt>
          <dd>
            {{
              https.mode === "self-signed"
                ? "The self-signed certificate Blindspot made"
                : `A Let's Encrypt certificate for ${https.host}`
            }}
          </dd>
        </dl>
        <p class="text-body-2 mt-2">
          After this the setup closes for good: the code stops working and these pages answer “not
          found”.
        </p>
        <div class="d-flex ga-2 mt-4">
          <v-btn variant="text" @click="go(2)">Back</v-btn>
          <v-btn color="primary" size="large" :loading="busy" @click="finish">
            Create the administrator
          </v-btn>
        </div>
      </div>
    </div>

    <div v-else>
      <h2 class="text-h6">Getting your certificate</h2>
      <p class="text-body-2">
        Your account is ready. Blindspot is now asking Let's Encrypt for a certificate for
        {{ https.host }}. It can take a few minutes.
      </p>
      <JobProgress v-if="job" :job="job" label="Getting the certificate" />
      <v-alert v-if="followFailure" type="error" variant="tonal" class="mt-3" role="alert">
        {{ followFailure }}
      </v-alert>
      <v-alert v-if="job?.status === 'succeeded'" type="success" variant="tonal" class="mt-3">
        The certificate is installed. Blindspot starts using it within a minute. From then on, open
        <a :href="address">{{ address }}</a>.
      </v-alert>
      <div class="d-flex ga-2 mt-4">
        <v-btn
          v-if="job?.status === 'failed' || followFailure"
          variant="tonal"
          @click="requestCertificate"
        >
          Try again
        </v-btn>
        <v-btn
          color="primary"
          size="large"
          :disabled="job?.status === 'running'"
          @click="router.push('/')"
        >
          {{ job?.status === "succeeded" ? "Continue" : "Continue without it" }}
        </v-btn>
      </div>
      <p v-if="job?.status === 'failed'" class="text-body-2 mt-2">
        You can carry on with the self-signed certificate and get this one later; the guide for
        setup says how.
      </p>
    </div>
  </AuthCard>
</template>
