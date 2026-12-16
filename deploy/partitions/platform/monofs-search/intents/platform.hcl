intent "platform" {
  intent_type = "standard"
  target_pusher = var.target_pusher
  locked = false
  target {
    cluster = var.cluster
    namespace = var.namespace
  }
  asset "monofs-search" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/monofs-search:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "grpc"
          containerPort = 9100
          servicePort = 9100
        },
        {
          name = "diagnostics"
          containerPort = 9101
          servicePort = 9101
        },
      ]
    }
  }
  asset "monofs-search-health" {
    type = "Probe"
    depends_on = ["monofs-search"]
    properties = {
      target = "monofs-search"
      type = "tcp"
      address = "monofs-search.${var.namespace}.svc.cluster.local"
      port = 9100
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
}
