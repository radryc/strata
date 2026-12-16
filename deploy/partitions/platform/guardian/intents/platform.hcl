intent "platform" {
  intent_type = "standard"
  target_pusher = var.target_pusher
  locked = false
  target {
    cluster = var.cluster
    namespace = var.namespace
  }
  asset "guardiand" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/guardiand:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "http"
          containerPort = 8090
          servicePort = 8090
        },
      ]
    }
  }
  asset "guardian-pusher-k8s" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/guardian-pusher-k8s:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
    }
  }
  asset "guardiand-health" {
    type = "Probe"
    depends_on = ["guardiand"]
    properties = {
      target = "guardiand"
      type = "http"
      url = "http://guardiand.${var.namespace}.svc.cluster.local:8090/health"
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
}
