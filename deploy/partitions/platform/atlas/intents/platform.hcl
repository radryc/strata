intent "platform" {
  intent_type = "standard"
  target_pusher = var.target_pusher
  locked = false
  target {
    cluster = var.cluster
    namespace = var.namespace
  }
  asset "atlasd" {
    type = "Compute"
    properties = {
      image = "${var.image_registry}/atlasd:${var.image_tag}"
      imagePullPolicy = "IfNotPresent"
      observeExisting = true
      ports = [
        {
          name = "http"
          containerPort = 8088
          servicePort = 8088
        },
        {
          name = "grpc"
          containerPort = 8089
          servicePort = 8089
        },
      ]
    }
  }
  asset "atlasd-health" {
    type = "Probe"
    depends_on = ["atlasd"]
    properties = {
      target = "atlasd"
      type = "http"
      url = "http://atlasd.${var.namespace}.svc.cluster.local:8088/readyz"
      interval = "30s"
      timeout = "3s"
      retries = 2
    }
  }
}
