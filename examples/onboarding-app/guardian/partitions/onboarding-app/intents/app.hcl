intent "app" {
  intent_type = "standard"
  target_pusher = "k8s-main"
  locked = false
  target {
    cluster = "k8s-main"
    namespace = "onboarding-app"
  }
  asset "app" {
    type = "Compute"
    properties = {
      image = "ghcr.io/your-org/onboarding-app:latest"
      imagePullPolicy = "IfNotPresent"
      env = {
        PORT = "8080"
      }
      ports = [
        {
          containerPort = 8080
          name = "http"
          protocol = "TCP"
          servicePort = 8080
        },
      ]
      resources = {
        limits = {
          cpu = "250m"
          memory = "256Mi"
        }
        requests = {
          cpu = "50m"
          memory = "64Mi"
        }
      }
    }
  }
  asset "app-health" {
    type = "Probe"
    depends_on = ["app"]
    properties = {
      target = "app"
      type = "http"
      path = "/healthz"
      port = 8080
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
}
