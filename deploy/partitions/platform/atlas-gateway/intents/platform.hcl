intent "platform" {
  intent_type = "standard"
  target_pusher = var.target_pusher
  locked = false
  target {
    cluster = var.cluster
    namespace = var.namespace
  }
  asset "atlas-gateway" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/atlas-gateway:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "http"
          containerPort = 8080
          servicePort = 8080
        },
      ]
    }
  }
  asset "atlas-gateway-health" {
    type = "Probe"
    depends_on = ["atlas-gateway"]
    properties = {
      target = "atlas-gateway"
      type = "http"
      url = "http://atlas-gateway.${var.namespace}.svc.cluster.local:8080/healthz"
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
}
