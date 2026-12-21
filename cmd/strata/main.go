// Command strata is the thin local installer for the Strata Helm chart.
//
// It wraps kind/k3d, ingress setup, image loading, and helm so a developer can
// run one command:
//
//	strata up                 // kind + ingress + published chart
//	strata up --local         // build sibling images, load them, then install
//	strata up --cluster k3d   // k3s parity (Traefik + local-path)
//	strata status
//	strata down
package main

import (
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"flag"
	"fmt"
	"net"
	neturl "net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const defaultRegistry = "ghcr.io/radryc/strata"

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	cmd, args := os.Args[1], os.Args[2:]
	var err error
	switch cmd {
	case "up":
		err = cmdUp(args)
	case "status":
		err = cmdStatus(args)
	case "down":
		err = cmdDown(args)
	case "version", "--version", "-v":
		fmt.Println("strata dev")
	case "help", "--help", "-h":
		usage()
	default:
		fmt.Fprintf(os.Stderr, "unknown command %q\n\n", cmd)
		usage()
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
}

// resolveFCBServiceAccount returns the GCP service-account JSON used by the
// FCB (fcm-bridge) partition. Explicit paths win; otherwise common workspace
// and home locations are checked. An empty result leaves FCM delivery on the
// metadata-server fallback while the console still starts.
func resolveFCBServiceAccount() string {
	if p := strings.TrimSpace(os.Getenv("STRATA_FCB_SERVICE_ACCOUNT_JSON")); p != "" {
		return p
	}
	candidates := []string{
		filepath.Join("..", "stratatools", "partitions", "shared", "secrets", "doctor-fcm-bridge-sa"),
		filepath.Join("..", "notfify", "fcm-bridge", "service-account.json"),
	}
	if home, err := os.UserHomeDir(); err == nil {
		candidates = append(candidates, filepath.Join(home, ".strata", "fcm-bridge-sa.json"))
	}
	for _, p := range candidates {
		if info, err := os.Stat(p); err == nil && !info.IsDir() {
			return p
		}
	}
	return ""
}

func envFirstNonEmpty(keys ...string) string {
	for _, key := range keys {
		if value := strings.TrimSpace(os.Getenv(key)); value != "" {
			return value
		}
	}
	return ""
}

// resolveOIDCClientSecret returns the existing OIDC client secret from the
// Helm release if present, otherwise a fresh high-entropy random value.
func resolveOIDCClientSecret(namespace string, t target) (string, error) {
	args := []string{"get", "values", "strata", "--namespace", namespace, "--output", "json"}
	args = append(args, t.helmFlags()...)
	out, err := exec.Command("helm", args...).Output()
	if err == nil {
		var values struct {
			Auth struct {
				OIDC struct {
					ClientSecret string `json:"clientSecret"`
				} `json:"oidc"`
			} `json:"auth"`
		}
		if json.Unmarshal(out, &values) == nil && strings.TrimSpace(values.Auth.OIDC.ClientSecret) != "" {
			return strings.TrimSpace(values.Auth.OIDC.ClientSecret), nil
		}
	}
	const alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
	buf := make([]byte, 40)
	if _, err := rand.Read(buf); err != nil {
		return "", fmt.Errorf("generate OIDC client secret: %w", err)
	}
	for i := range buf {
		buf[i] = alphabet[int(buf[i])%len(alphabet)]
	}
	return string(buf), nil
}

func usage() {
	fmt.Print(`strata — portable Strata installer

Usage:
  strata up [flags]       create a cluster (optional) and install the chart
  strata status [flags]   show the release, pods, and ingress
  strata down [flags]     uninstall the release (and optionally the cluster)
  strata version

Common flags:
  --namespace string      release namespace (default "strata")
  --kubeconfig string     kubeconfig for an existing cluster
  --dry-run               print commands without executing them

Up flags:
  --cluster string        kind | k3d | existing (default "kind")
  --name string           kind/k3d cluster name (default "strata-dev")
  --chart string          chart path or OCI reference (default "deploy/helm/strata")
  --version string        chart version (OCI charts)
  --values string         values file
  --registry string       image registry prefix (default "` + defaultRegistry + `")
  --tag string            image tag (default "latest"; --local uses "dev")
  --ingress-class string  ingress class (default nginx for kind, traefik for k3d)
  --local                 build sibling images and load them before installing
  --skip-build            with --local, load existing :dev images instead of building
  --skip-cluster          do not create the kind/k3d cluster
  --skip-metrics-server   do not install metrics-server on kind
  --no-wait               do not wait for the release to become ready
  --atlas                 deploy Atlas capacity management (default true; use --atlas=false to disable)
  --atlas-mode string     Atlas mode: observe (default) or active
  --atlas-gateway         deploy atlas-gateway API/LLM proxy (default true)
  --atlas-monofs-router string
                          MonoFS router address for /atlas/v1 (empty: in-cluster
                          monofs-router; "local": PVC filesystem fallback)
  --atlas-default-poolset bind default Guardian partitions to the default Atlas
                          pool set and seed its pools/rates (default true)
  --atlas-poolset string  default Atlas CapacityPoolSet name (default "default")
  --atlas-home-pool string home pool in the default pool set (default atlas.pool)
  --atlas-pool string     Atlas pool for this cluster's agent (default aws-eu)
  --atlas-cluster-name string
                          Atlas clusterName for this cluster's agent
  --guardian-pusher string
                          Guardian Kubernetes pusher name (default k8s-main)
  --guardian-cluster string
                          Guardian target cluster name (default k8s-main)
  --tls-pqc string        post-quantum TLS 1.3 key-exchange policy: off | preferred | required (default "preferred")
  --pq-require-commit-sig
                          reject MonoFS source pushes without a valid hybrid Ed25519+ML-DSA-65 signature (default false)
  --vpn                   also deploy Fencepost (control plane + connector +
                          bootstrap invite) and print a ready "fencepost join" link
  --fencepost-url string  external control-plane URL for --vpn clients (default
                          http://127.0.0.1:41899 for local kind/k3d)
  --fencepost-cluster-name string
                          Strata cluster label for the connector (default: --name)
  --gcp-project string    GCP/Firebase project ID for FCB/FCM notifications
                          (env: STRATA_FCB_GCP_PROJECT_ID or GCP_PROJECT_ID;
                          default: chart fcb.projectId, strata-gcp-dev)

Status flags:
  --cluster string        kind | k3d | existing
  --name string           kind/k3d cluster name (default "strata-dev")
  --vpn                   show Fencepost VPN join link, control URL, and client setup
  --fencepost-url string  override the control URL shown in the join link

Down flags:
  --cluster string        kind | k3d | existing
  --name string           cluster name (scopes --delete-cluster to one cluster)
  --delete-cluster        delete the kind/k3d cluster after uninstalling;
                          without --name, deletes all local strata-* clusters
`)
}

type common struct {
	namespace  string
	kubeconfig string
	dryRun     bool
}

func addCommon(fs *flag.FlagSet, c *common) {
	fs.StringVar(&c.namespace, "namespace", "strata", "release namespace")
	fs.StringVar(&c.kubeconfig, "kubeconfig", "", "kubeconfig for an existing cluster")
	fs.BoolVar(&c.dryRun, "dry-run", false, "print commands without executing them")
}

type target struct {
	cluster    string
	name       string
	kubeconfig string
	kubeCtx    string
}

func newTarget(cluster, name, kubeconfig string) (target, error) {
	switch cluster {
	case "kind", "k3d", "existing":
	default:
		return target{}, fmt.Errorf("unknown --cluster %q (use kind, k3d, or existing)", cluster)
	}
	t := target{cluster: cluster, name: name, kubeconfig: kubeconfig}
	if kubeconfig == "" {
		switch cluster {
		case "kind":
			t.kubeCtx = "kind-" + name
		case "k3d":
			t.kubeCtx = "k3d-" + name
		}
	}
	return t, nil
}

func (t target) helmFlags() []string {
	var out []string
	if t.kubeconfig != "" {
		out = append(out, "--kubeconfig", t.kubeconfig)
	} else if t.kubeCtx != "" {
		out = append(out, "--kube-context", t.kubeCtx)
	}
	return out
}

func (t target) kubectlFlags() []string {
	var out []string
	if t.kubeconfig != "" {
		out = append(out, "--kubeconfig", t.kubeconfig)
	} else if t.kubeCtx != "" {
		out = append(out, "--context", t.kubeCtx)
	}
	return out
}

func cmdUp(args []string) error {
	fs := flag.NewFlagSet("up", flag.ContinueOnError)
	var c common
	addCommon(fs, &c)
	cluster := fs.String("cluster", "kind", "kind | k3d | existing")
	name := fs.String("name", "strata-dev", "kind/k3d cluster name")
	chart := fs.String("chart", filepath.Join("deploy", "helm", "strata"), "chart path or OCI reference")
	version := fs.String("version", "", "chart version")
	values := fs.String("values", "", "values file")
	registry := fs.String("registry", defaultRegistry, "image registry prefix")
	tag := fs.String("tag", "latest", "image tag")
	ingressClass := fs.String("ingress-class", "", "ingress class")
	local := fs.Bool("local", false, "build and load local images")
	skipBuild := fs.Bool("skip-build", false, "load existing local images instead of building them")
	skipCluster := fs.Bool("skip-cluster", false, "do not create the cluster")
	skipMetricsServer := fs.Bool("skip-metrics-server", false, "do not install metrics-server on kind")
	noWait := fs.Bool("no-wait", false, "do not wait for readiness")
	atlasEnabled := fs.Bool("atlas", true, "deploy Atlas capacity management")
	atlasMode := fs.String("atlas-mode", "observe", "Atlas mode: observe or active")
	atlasGateway := fs.Bool("atlas-gateway", true, "deploy atlas-gateway proxy")
	atlasMonofsRouter := fs.String("atlas-monofs-router", "", "MonoFS router for /atlas/v1 (empty: in-cluster; local: PVC fallback)")
	atlasDefaultPoolSet := fs.Bool("atlas-default-poolset", true, "seed and bind default partitions to the Atlas default pool set")
	atlasPoolSet := fs.String("atlas-poolset", "default", "default Atlas CapacityPoolSet name")
	atlasHomePool := fs.String("atlas-home-pool", "", "home pool in the default Atlas pool set (default atlas.pool)")
	atlasPool := fs.String("atlas-pool", "", "Atlas pool for this cluster's agent")
	atlasClusterName := fs.String("atlas-cluster-name", "", "Atlas clusterName for this cluster's agent")
	guardianPusher := fs.String("guardian-pusher", "", "Guardian Kubernetes pusher name")
	guardianCluster := fs.String("guardian-cluster", "", "Guardian target cluster name")
	tlsPQC := fs.String("tls-pqc", "preferred", "post-quantum TLS policy: off | preferred | required")
	pqRequireCommitSig := fs.Bool("pq-require-commit-sig", false, "require hybrid Ed25519+ML-DSA-65 commit signatures")
	vpnEnabled := fs.Bool("vpn", false, "deploy Fencepost VPN control plane + connector and print a join link")
	fencepostURLFlag := fs.String("fencepost-url", "", "external Fencepost control-plane URL (default http://127.0.0.1:41899 for local kind/k3d)")
	fencepostClusterFlag := fs.String("fencepost-cluster-name", "", "Strata cluster label for the Fencepost connector (default --name)")
	gcpProjectFlag := fs.String("gcp-project", envFirstNonEmpty("STRATA_FCB_GCP_PROJECT_ID", "GCP_PROJECT_ID"), "GCP/Firebase project ID for FCB FCM notifications (default chart value)")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *atlasMode != "observe" && *atlasMode != "active" {
		return fmt.Errorf("invalid --atlas-mode %q (use observe or active)", *atlasMode)
	}
	pqcPolicy := strings.ToLower(strings.TrimSpace(*tlsPQC))
	switch pqcPolicy {
	case "off", "preferred", "required":
	default:
		return fmt.Errorf("invalid --tls-pqc %q (use off, preferred, or required)", *tlsPQC)
	}
	t, err := newTarget(*cluster, *name, c.kubeconfig)
	if err != nil {
		return err
	}
	fencepostCluster := strings.TrimSpace(*fencepostClusterFlag)
	if fencepostCluster == "" {
		fencepostCluster = *name
	}
	fencepostURL := strings.TrimRight(strings.TrimSpace(*fencepostURLFlag), "/")
	if *vpnEnabled && fencepostURL == "" {
		switch t.cluster {
		case "kind", "k3d":
			fencepostURL = defaultFencepostControlURL()
		default:
			return fmt.Errorf("--fencepost-url is required with --vpn on --cluster=%s (use a reachable external control URL)", t.cluster)
		}
	}
	class := *ingressClass
	if class == "" {
		switch t.cluster {
		case "kind":
			class = "nginx"
		case "k3d":
			class = "traefik"
		}
	}
	if *skipBuild {
		// Loading existing images is still a local-image operation.
		*local = true
	}
	if *local && *tag == "latest" {
		*tag = "dev"
	}

	if !*skipCluster {
		switch t.cluster {
		case "kind":
			if err := ensureKind(*name, filepath.Join("deploy", "kind", "cluster.yaml"), c.dryRun); err != nil {
				return err
			}
			if class == "nginx" {
				if err := ensureIngressNginx(t, c.dryRun); err != nil {
					return err
				}
			}
			// k8s-top (legacy-observability) and the cost/coverage dashboards read the
			// metrics API. Kind does not ship metrics-server; install it and
			// accept the self-signed kubelet certificate before the Helm
			// post-install job reconciles the partition.
			if !*skipMetricsServer {
				if err := ensureMetricsServer(t, c.dryRun); err != nil {
					return err
				}
			}
		case "k3d":
			if err := ensureK3d(filepath.Join("deploy", "k3d", "cluster.yaml"), *name, c.dryRun); err != nil {
				return err
			}
		}
	}

	if *local {
		if err := buildLocalImages(*registry, *tag, t.cluster, *name, *skipBuild, c.dryRun); err != nil {
			return err
		}
	}

	helmArgs := []string{"upgrade", "--install", "strata", *chart,
		"--namespace", c.namespace, "--create-namespace",
		"--set", fmt.Sprintf("images.registry=%s", *registry),
		"--set", fmt.Sprintf("images.tag=%s", *tag),
		"--set", fmt.Sprintf("atlas.enabled=%t", *atlasEnabled),
		"--set", fmt.Sprintf("atlas.mode=%s", *atlasMode),
		"--set", fmt.Sprintf("atlas.gatewayEnabled=%t", *atlasEnabled && *atlasGateway),
		"--set", fmt.Sprintf("tls.pqc=%s", pqcPolicy),
	}
	if strings.TrimSpace(*values) == "" {
		// The default local install has no values file: generate (or reuse
		// from the existing Helm release) a high-entropy OIDC client secret so
		// the chart never ships a predictable shared secret.
		secret, err := resolveOIDCClientSecret(c.namespace, t)
		if err != nil {
			return err
		}
		helmArgs = append(helmArgs,
			"--set-string", "auth.oidc.clientSecret="+secret,
			"--set-string", "authentik.oidcClientSecret="+secret,
		)
	}
	if fcbSA := resolveFCBServiceAccount(); fcbSA != "" {
		helmArgs = append(helmArgs, "--set-file", "fcb.serviceAccountJson="+fcbSA)
	} else {
		fmt.Println("note: no FCB service-account JSON found; set STRATA_FCB_SERVICE_ACCOUNT_JSON to enable FCM delivery (console still starts)")
	}
	if project := strings.TrimSpace(*gcpProjectFlag); project != "" {
		helmArgs = append(helmArgs, "--set", "fcb.projectId="+project)
	}
	if *pqRequireCommitSig {
		helmArgs = append(helmArgs, "--set", "monofs.pqRequireCommitSig=true")
	}
	if *vpnEnabled {
		helmArgs = append(helmArgs,
			"--set", "fencepost.enabled=true",
			"--set", "fencepost.clusterName="+fencepostCluster,
			"--set", "fencepost.control.externalUrl="+fencepostURL,
		)
		if t.cluster == "kind" || t.cluster == "k3d" {
			advertiseHost := ""
			if parsed, perr := neturl.Parse(fencepostURL); perr == nil {
				advertiseHost = parsed.Hostname()
			}
			if advertiseHost == "" || advertiseHost == "127.0.0.1" || strings.EqualFold(advertiseHost, "localhost") {
				if parsed, perr := neturl.Parse(defaultFencepostControlURL()); perr == nil {
					advertiseHost = parsed.Hostname()
				}
			}
			if advertiseHost != "" {
				helmArgs = append(helmArgs, "--set", "fencepost.connector.advertiseEndpoints="+net.JoinHostPort(advertiseHost, "41820"))
			}
		}
	}
	if strings.TrimSpace(*atlasMonofsRouter) != "" {
		helmArgs = append(helmArgs, "--set", "atlas.monofsRouter="+strings.TrimSpace(*atlasMonofsRouter))
	}
	helmArgs = append(helmArgs, "--set", fmt.Sprintf("atlas.defaultPoolSet.enabled=%t", *atlasEnabled && *atlasDefaultPoolSet))
	if *atlasEnabled && *atlasDefaultPoolSet {
		if name := strings.TrimSpace(*atlasPoolSet); name != "" {
			helmArgs = append(helmArgs, "--set", "atlas.defaultPoolSet.name="+name)
		}
		if hp := strings.TrimSpace(*atlasHomePool); hp != "" {
			helmArgs = append(helmArgs, "--set", "atlas.defaultPoolSet.homePool="+hp, "--set", "atlas.homePool="+hp)
		}
	}
	if p := strings.TrimSpace(*atlasPool); p != "" {
		helmArgs = append(helmArgs, "--set", "atlas.pool="+p, "--set", "atlas.ownedPools="+p)
	}
	if cn := strings.TrimSpace(*atlasClusterName); cn != "" {
		helmArgs = append(helmArgs, "--set", "atlas.clusterName="+cn)
	}
	if gp := strings.TrimSpace(*guardianPusher); gp != "" {
		helmArgs = append(helmArgs, "--set", "guardian.pusherName="+gp)
	}
	if gc := strings.TrimSpace(*guardianCluster); gc != "" {
		helmArgs = append(helmArgs, "--set", "guardian.clusterName="+gc)
	}
	if *local {
		// Local bootstrap enables every P0 demo surface so the guided tour can
		// exercise backup/drill, chaos worker, runbook worker, FCB, Kestrel and
		// Atlas without a second upgrade step. Production chart defaults stay
		// opt-in (Atlas is explicitly enabled above for CLI installs).
		helmArgs = append(helmArgs,
			"--set", "backup.enabled=true",
			"--set", "backup.sources.monofs=true",
			"--set", "backup.sources.kestrel=true",
			"--set", "chaos.enabled=true",
			"--set", "runbook.worker.enabled=true",
			"--set", "doctor.sentinel.deliveryEnabled=true",
			"--set", "atlas.costBlend=true",
		)
	}
	if class != "" {
		helmArgs = append(helmArgs, "--set", fmt.Sprintf("ingress.className=%s", class))
	}
	if *version != "" {
		helmArgs = append(helmArgs, "--version", *version)
	}
	if *values != "" {
		helmArgs = append(helmArgs, "--values", *values)
	}
	helmArgs = append(helmArgs, t.helmFlags()...)
	// Local kind clusters use WaitForFirstConsumer storage. The kestrel PVC has
	// no consumer until the post-install partition job creates the Deployment,
	// so `helm --wait` deadlocks on the pending PVC. Let the hook run and use
	// the status output instead of waiting for every resource.
	if !*noWait && !*local {
		helmArgs = append(helmArgs, "--wait", "--timeout", "10m")
	}
	if *local && !*noWait {
		fmt.Printf("note: local installs skip helm --wait (WaitForFirstConsumer PVCs); waiting for workloads afterwards\n")
	}
	if err := run(c.dryRun, "helm", helmArgs...); err != nil {
		return err
	}

	if *local && !*noWait {
		// Helm cannot --wait on this chart because the kestrel PVC has no
		// consumer until the post-install job creates the Deployment. Wait for
		// the actual Deployments after helm returns so callers (and browser
		// users hitting authentik.strata.local) do not race first-boot
		// migrations and see an ingress 503.
		fmt.Println("\nWaiting for workloads to become ready.")
		fmt.Println("First boot of Authentik runs database migrations and can take 1-2 minutes;")
		fmt.Println("the portal will return 503 until authentik-server passes its readiness probe.")
		if err := waitForDeployments(c.namespace, t, 5*time.Minute, c.dryRun); err != nil {
			return err
		}
		if nsExists("authentik", t, c.dryRun) {
			fmt.Println("Waiting for Authentik migrations / server readiness ...")
			if err := waitForDeployments("authentik", t, 5*time.Minute, c.dryRun); err != nil {
				return err
			}
		}
	}

	fmt.Println("\nStrata installed.")
	if !*vpnEnabled && t.cluster == "kind" {
		hosts := "guardian.strata.local monofs.strata.local doctor.strata.local agent.strata.local lb.strata.local fcb.strata.local grafana.strata.local prometheus.strata.local authentik.strata.local kestrel.strata.local fencepost.strata.local 3000.lb.strata.local 8080.lb.strata.local 8082.lb.strata.local 8083.lb.strata.local 8090.lb.strata.local 9090.lb.strata.local 18080.lb.strata.local 28088.lb.strata.local"
		if *atlasEnabled {
			hosts += " atlas.strata.local"
			if *atlasGateway {
				hosts += " atlas-gateway.strata.local"
			}
		}
		fmt.Printf("Add to /etc/hosts: 127.0.0.1 %s\n", hosts)
	}
	if err := printStatus(c.namespace, t, c.dryRun); err != nil {
		return err
	}
	if *vpnEnabled {
		if err := printFencepostAccessSummary(c.namespace, t, fencepostURL, fencepostCluster, *atlasEnabled, *atlasGateway, c.dryRun); err != nil {
			fmt.Fprintf(os.Stderr, "warning: could not read Fencepost invite token: %v\n", err)
			fmt.Printf("Fencepost control URL: %s (read invite token with: kubectl -n %s get secret fencepost-secrets -o jsonpath='{.data.FENCEPOST_INVITE_TOKEN}' | base64 -d)\n", fencepostURL, c.namespace)
		}
	}
	return nil
}

func fencepostInviteToken(namespace string, t target, dryRun bool) (string, error) {
	if dryRun {
		return "<invite-token>", nil
	}
	args := []string{"-n", namespace, "get", "secret", "fencepost-secrets", "-o", "jsonpath={.data.FENCEPOST_INVITE_TOKEN}"}
	args = append(args, t.kubectlFlags()...)
	out, err := exec.Command("kubectl", args...).Output()
	if err != nil {
		return "", err
	}
	encoded := strings.TrimSpace(string(out))
	if encoded == "" {
		return "", fmt.Errorf("FENCEPOST_INVITE_TOKEN is empty in secret %s/fencepost-secrets", namespace)
	}
	decoded, err := base64.StdEncoding.DecodeString(encoded)
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(decoded)), nil
}

func looksLikeWSL() bool {
	if strings.TrimSpace(os.Getenv("WSL_DISTRO_NAME")) != "" {
		return true
	}
	if raw, err := os.ReadFile("/proc/sys/kernel/osrelease"); err == nil && strings.Contains(strings.ToLower(string(raw)), "microsoft") {
		return true
	}
	return false
}

func defaultFencepostControlURL() string {
	host := "127.0.0.1"
	if looksLikeWSL() {
		// Windows cannot reach the WSL loopback; use the WSL host's LAN/route
		// source address so the join link works from Windows as well.
		if out, err := exec.Command("ip", "route", "get", "1.1.1.1").Output(); err == nil {
			for _, field := range strings.Fields(string(out)) {
				if field == "src" {
					continue
				}
			}
			fields := strings.Fields(string(out))
			for i := 0; i+1 < len(fields); i++ {
				if fields[i] == "src" && strings.TrimSpace(fields[i+1]) != "" {
					host = strings.TrimSpace(fields[i+1])
					break
				}
			}
		}
		if host == "127.0.0.1" {
			if out, err := exec.Command("hostname", "-I").Output(); err == nil {
				if f := strings.Fields(string(out)); len(f) > 0 {
					host = f[0]
				}
			}
		}
	}
	return "http://" + host + ":41899"
}

func kubectlSecretValue(namespace string, t target, secretName, key string, dryRun bool, placeholder string) string {
	if dryRun {
		return placeholder
	}
	args := []string{"-n", namespace, "get", "secret", secretName, "-o", "jsonpath={.data." + key + "}"}
	args = append(args, t.kubectlFlags()...)
	out, err := exec.Command("kubectl", args...).Output()
	if err != nil {
		return "<unavailable>"
	}
	encoded := strings.TrimSpace(string(out))
	if encoded == "" {
		return "<unavailable>"
	}
	decoded, err := base64.StdEncoding.DecodeString(encoded)
	if err != nil {
		return "<unavailable>"
	}
	return strings.TrimSpace(string(decoded))
}

func printFencepostAccessSummary(namespace string, t target, controlURL, clusterName string, atlasEnabled, atlasGateway, dryRun bool) error {
	token, err := fencepostInviteToken(namespace, t, dryRun)
	if err != nil {
		return err
	}
	q := neturl.Values{}
	q.Set("control", controlURL)
	q.Set("token", token)
	q.Set("tenant", "default")
	link := "fencepost://join?" + q.Encode()

	authentikPassword := kubectlSecretValue("authentik", t, "authentik", "AUTHENTIK_BOOTSTRAP_PASSWORD", dryRun, "<authentik-password>")
	grafanaPassword := kubectlSecretValue(namespace, t, "strata-secrets", "GRAFANA_ADMIN_PASSWORD", dryRun, "<grafana-password>")
	prometheusPassword := kubectlSecretValue(namespace, t, "strata-prometheus-auth", "password", dryRun, "<prometheus-password>")
	atlasToken := kubectlSecretValue(namespace, t, "strata-secrets", "ATLAS_TOKEN", dryRun, "<atlas-token>")
	fencepostAdmin := kubectlSecretValue(namespace, t, "fencepost-secrets", "FENCEPOST_ADMIN_TOKEN", dryRun, "<fencepost-admin-token>")

	fmt.Println()
	fmt.Println("======================================================================")
	fmt.Println("  Fencepost VPN is ready. Access summary:")
	fmt.Println("======================================================================")
	fmt.Printf("  Cluster:     %s\n", clusterName)
	fmt.Printf("  Control URL: %s\n", controlURL)
	fmt.Printf("  Join link:   %s\n", link)
	fmt.Println()
	fmt.Println("  Install Fencepost, then join:")
	fmt.Println("    Linux:   ./fencepost-setup.sh   (paste the join link)  OR  sudo apt/dnf install ./fencepost_*")
	fmt.Println("    Windows: fencepost-setup.exe as Administrator (paste the join link)")
	fmt.Println("  After joining, open http://guardian.strata.local — MeshDNS handles all *.strata.local names.")
	fmt.Println()
	fmt.Println("  URLs (after joining VPN):")
	fmt.Println("    Guardian UI/API       http://guardian.strata.local")
	fmt.Println("    MonoFS UI             http://monofs.strata.local      (Authentik SSO)")
	fmt.Println("    Doctor UI             http://doctor.strata.local      (Authentik SSO)")
	fmt.Println("    Kestrel               http://kestrel.strata.local     (Authentik SSO)")
	fmt.Println("    Agent                 http://agent.strata.local       (Authentik OIDC)")
	fmt.Println("    FCB console           http://fcb.strata.local         (Authentik SSO)")
	fmt.Println("    Fencepost Console     http://fencepost.strata.local   (Admin token below)")
	fmt.Println("    LB Edge dashboard     http://lb.strata.local")
	fmt.Println("    Grafana               http://grafana.strata.local")
	fmt.Println("    Prometheus            http://prometheus.strata.local")
	if atlasEnabled {
		fmt.Println("    Atlas API             http://atlas.strata.local")
		if atlasGateway {
			fmt.Println("    Atlas Gateway         http://atlas-gateway.strata.local")
		}
	}
	fmt.Println("    LB ports              http://3000.lb.strata.local, 8080.lb.strata.local,")
	fmt.Println("                          8082.lb.strata.local, 8083.lb.strata.local, 8090.lb.strata.local,")
	fmt.Println("                          9090.lb.strata.local, 18080.lb.strata.local, 28088.lb.strata.local")
	fmt.Println()
	fmt.Println("  Credentials (local dev):")
	fmt.Printf("    Authentik (SSO)       akadmin / %s\n", authentikPassword)
	fmt.Printf("    Grafana               admin / %s\n", grafanaPassword)
	fmt.Printf("    Prometheus (basic)    admin / %s\n", prometheusPassword)
	fmt.Printf("    Atlas API             Authorization: Bearer %s\n", atlasToken)
	fmt.Printf("    Fencepost Admin API   %s  (Authorization: Bearer %s)\n", controlURL, fencepostAdmin)
	fmt.Println("    Fencepost connector   env FENCEPOST_AUTH_KEY (secret fencepost-secrets)")
	fmt.Println("======================================================================")
	fmt.Println("  Re-print this summary anytime: ./bin/strata status --vpn")
	if dryRun {
		fmt.Println("  (dry-run: secrets/placeholder values shown)")
	}
	return nil
}

func printFencepostInstructions(namespace string, t target, controlURL, clusterName string, dryRun bool) error {
	return printFencepostAccessSummary(namespace, t, controlURL, clusterName, true, true, dryRun)
}

func cmdStatus(args []string) error {
	fs := flag.NewFlagSet("status", flag.ContinueOnError)
	var c common
	addCommon(fs, &c)
	cluster := fs.String("cluster", "kind", "kind | k3d | existing")
	name := fs.String("name", "strata-dev", "kind/k3d cluster name")
	vpn := fs.Bool("vpn", false, "show Fencepost VPN join link, control URL, and client setup")
	fencepostURLFlag := fs.String("fencepost-url", "", "override the Fencepost control URL shown in the join link")
	if err := fs.Parse(args); err != nil {
		return err
	}
	t, err := newTarget(*cluster, *name, c.kubeconfig)
	if err != nil {
		return err
	}
	if err := printStatus(c.namespace, t, c.dryRun); err != nil {
		return err
	}
	if *vpn {
		return printFencepostStatus(c.namespace, t, strings.TrimRight(strings.TrimSpace(*fencepostURLFlag), "/"), c.dryRun)
	}
	return nil
}

func printFencepostStatus(namespace string, t target, externalURLOverride string, dryRun bool) error {
	if dryRun {
		url := externalURLOverride
		if url == "" {
			url = "http://127.0.0.1:41899"
		}
		return printFencepostInstructions(namespace, t, url, t.name, true)
	}
	args := []string{"get", "values", "strata", "--namespace", namespace, "--output", "json"}
	args = append(args, t.helmFlags()...)
	out, err := exec.Command("helm", args...).Output()
	if err != nil {
		return fmt.Errorf("read Fencepost VPN settings from Helm release: %w", err)
	}
	var values struct {
		Fencepost struct {
			Enabled     bool   `json:"enabled"`
			ClusterName string `json:"clusterName"`
			Control     struct {
				ExternalURL string `json:"externalUrl"`
			} `json:"control"`
		} `json:"fencepost"`
	}
	if err := json.Unmarshal(out, &values); err != nil {
		return fmt.Errorf("decode Helm release values: %w", err)
	}
	if !values.Fencepost.Enabled {
		return fmt.Errorf("Fencepost VPN is not enabled in release %q; install it with: strata up --vpn", "strata")
	}
	url := externalURLOverride
	if url == "" {
		url = strings.TrimRight(strings.TrimSpace(values.Fencepost.Control.ExternalURL), "/")
	}
	if url == "" {
		if t.cluster == "kind" || t.cluster == "k3d" {
			url = defaultFencepostControlURL()
		} else {
			return fmt.Errorf("no external control URL recorded for --vpn; pass --fencepost-url <reachable-url>")
		}
	} else if t.cluster == "kind" || t.cluster == "k3d" {
		// WSL loopback is not reachable from Windows; re-point loopback-only
		// recorded URLs to the WSL LAN/route source address when printing.
		if looksLikeWSL() {
			if parsed, perr := neturl.Parse(url); perr == nil && (parsed.Hostname() == "127.0.0.1" || strings.EqualFold(parsed.Hostname(), "localhost")) {
				url = defaultFencepostControlURL()
			}
		}
	}
	cluster := values.Fencepost.ClusterName
	if cluster == "" {
		cluster = t.name
	}
	return printFencepostInstructions(namespace, t, url, cluster, false)
}

func printStatus(namespace string, t target, dryRun bool) error {
	fmt.Println("\n== release ==")
	if err := run(dryRun, "helm", append([]string{"status", "strata", "--namespace", namespace}, t.helmFlags()...)...); err != nil {
		return err
	}
	fmt.Println("\n== pods ==")
	if err := run(dryRun, "kubectl", append([]string{"-n", namespace, "get", "pods"}, t.kubectlFlags()...)...); err != nil {
		return err
	}
	fmt.Println("\n== ingress ==")
	_ = run(dryRun, "kubectl", append([]string{"-n", namespace, "get", "ingress"}, t.kubectlFlags()...)...)
	fmt.Println("\n== atlas ==")
	if err := run(dryRun, "kubectl", append([]string{
		"-n", namespace, "get", "deploy,daemonset,svc",
		"-l", "app.kubernetes.io/name=atlas",
	}, t.kubectlFlags()...)...); err != nil {
		fmt.Println("Atlas is not enabled in this release (install with --atlas or set atlas.enabled=true).")
	}
	return nil
}

func cmdDown(args []string) error {
	fs := flag.NewFlagSet("down", flag.ContinueOnError)
	var c common
	addCommon(fs, &c)
	cluster := fs.String("cluster", "kind", "kind | k3d | existing")
	name := fs.String("name", "strata-dev", "kind/k3d cluster name")
	deleteCluster := fs.Bool("delete-cluster", false, "delete the kind/k3d cluster(s)")
	if err := fs.Parse(args); err != nil {
		return err
	}
	t, err := newTarget(*cluster, *name, c.kubeconfig)
	if err != nil {
		return err
	}
	explicitName := flagWasSet(fs, "name")
	explicitCluster := flagWasSet(fs, "cluster")
	targets := []target{t}
	if *deleteCluster && !explicitName && t.cluster != "existing" && c.kubeconfig == "" {
		var discovered []target
		if !explicitCluster || t.cluster == "kind" {
			for _, name := range selectStrataClusters(listKindClusters(), t.name) {
				discovered = append(discovered, target{cluster: "kind", name: name, kubeCtx: "kind-" + name})
			}
		}
		if !explicitCluster || t.cluster == "k3d" {
			for _, name := range selectStrataClusters(listK3dClusters(), t.name) {
				discovered = append(discovered, target{cluster: "k3d", name: name, kubeCtx: "k3d-" + name})
			}
		}
		if len(discovered) > 0 {
			targets = discovered
		}
	}

	var firstErr error
	for _, target := range targets {
		if *deleteCluster && !c.dryRun && (target.cluster == "kind" || target.cluster == "k3d") && !clusterExists(target) {
			fmt.Printf("%s cluster %q not found; skipping\n", target.cluster, target.name)
			continue
		}
		if err := run(c.dryRun, "helm", append([]string{"uninstall", "strata", "--namespace", c.namespace}, target.helmFlags()...)...); err != nil {
			fmt.Fprintf(os.Stderr, "warning: helm uninstall failed for %s cluster %q: %v\n", target.cluster, target.name, err)
		}
		if *deleteCluster {
			switch target.cluster {
			case "kind":
				if err := run(c.dryRun, "kind", "delete", "cluster", "--name", target.name); err != nil && firstErr == nil {
					firstErr = err
				}
			case "k3d":
				if err := run(c.dryRun, "k3d", "cluster", "delete", target.name); err != nil && firstErr == nil {
					firstErr = err
				}
			}
		}
	}
	return firstErr
}

func flagWasSet(fs *flag.FlagSet, name string) bool {
	found := false
	fs.Visit(func(f *flag.Flag) {
		if f.Name == name {
			found = true
		}
	})
	return found
}

func listKindClusters() []string {
	out, err := exec.Command("kind", "get", "clusters").Output()
	if err != nil {
		return nil
	}
	return splitLines(string(out))
}

func listK3dClusters() []string {
	out, err := exec.Command("k3d", "cluster", "list", "--no-headers").Output()
	if err != nil {
		return nil
	}
	var names []string
	for _, line := range strings.Split(string(out), "\n") {
		fields := strings.Fields(line)
		if len(fields) > 0 {
			names = append(names, fields[0])
		}
	}
	return names
}

func splitLines(raw string) []string {
	var out []string
	for _, line := range strings.Split(raw, "\n") {
		if line = strings.TrimSpace(line); line != "" {
			out = append(out, line)
		}
	}
	return out
}

func isStrataClusterName(name string) bool {
	return name == "strata" || strings.HasPrefix(name, "strata-")
}

// selectStrataClusters returns every local cluster that belongs to the Strata
// workspace (the default target plus any strata-* multi-cluster deployments
// such as strata-region-b).
func selectStrataClusters(all []string, defaultName string) []string {
	seen := map[string]bool{}
	var out []string
	for _, name := range all {
		name = strings.TrimSpace(name)
		if name == "" || seen[name] {
			continue
		}
		if name != defaultName && !isStrataClusterName(name) {
			continue
		}
		seen[name] = true
		out = append(out, name)
	}
	return out
}

func clusterExists(t target) bool {
	switch t.cluster {
	case "kind":
		return kindClusterExists(t.name)
	case "k3d":
		for _, name := range listK3dClusters() {
			if name == t.name {
				return true
			}
		}
		return false
	default:
		return true
	}
}

func ensureKind(name, config string, dryRun bool) error {
	if kindClusterExists(name) {
		fmt.Printf("kind cluster %q already exists\n", name)
		return nil
	}
	return run(dryRun, "kind", "create", "cluster", "--name", name, "--config", config)
}

func kindClusterExists(name string) bool {
	for _, existing := range listKindClusters() {
		if existing == name {
			return true
		}
	}
	return false
}

func ensureK3d(config, name string, dryRun bool) error {
	out, _ := exec.Command("k3d", "cluster", "list", "--no-headers").Output()
	for _, line := range strings.Split(string(out), "\n") {
		if strings.HasPrefix(strings.TrimSpace(line), name+" ") {
			fmt.Printf("k3d cluster %q already exists\n", name)
			return nil
		}
	}
	return run(dryRun, "k3d", "cluster", "create", "--config", config)
}

func ensureIngressNginx(t target, dryRun bool) error {
	const manifest = "https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml"
	if err := run(dryRun, "kubectl", append([]string{"apply", "-f", manifest}, t.kubectlFlags()...)...); err != nil {
		return err
	}
	// Wait for the Deployment, not a Pod selector. Immediately after apply the
	// controller Pod does not exist yet, so `kubectl wait pod --selector=...`
	// fails with "no matching resources found". rollout status waits for the
	// Deployment to create and become ready.
	return run(dryRun, "kubectl", append([]string{"-n", "ingress-nginx", "rollout", "status",
		"deployment/ingress-nginx-controller", "--timeout=180s"}, t.kubectlFlags()...)...)
}

func ensureMetricsServer(t target, dryRun bool) error {
	const manifest = "https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml"
	if err := run(dryRun, "kubectl", append([]string{"apply", "-f", manifest}, t.kubectlFlags()...)...); err != nil {
		return err
	}
	// kind kubelets present self-signed certificates.
	_ = run(dryRun, "kubectl", append([]string{"-n", "kube-system", "patch", "deploy", "metrics-server",
		"--type=json", "-p",
		`[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]`},
		t.kubectlFlags()...)...)
	return run(dryRun, "kubectl", append([]string{"-n", "kube-system", "rollout", "status",
		"deploy/metrics-server", "--timeout=180s"}, t.kubectlFlags()...)...)
}

func buildLocalImages(registry, tag, cluster, name string, skipBuild, dryRun bool) error {
	script := filepath.Join("scripts", "local-images.sh")
	if _, err := os.Stat(script); err != nil {
		return fmt.Errorf("%s not found; run from the strata checkout", script)
	}
	cmd := exec.Command("bash", script)
	cmd.Env = append(os.Environ(),
		"STRATA_IMAGE_REGISTRY="+registry,
		"STRATA_IMAGE_TAG="+tag,
		"STRATA_CLUSTER="+cluster,
		"STRATA_CLUSTER_NAME="+name,
	)
	if skipBuild {
		cmd.Env = append(cmd.Env, "STRATA_SKIP_BUILD=1")
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	skipEnv := ""
	if skipBuild {
		skipEnv = "STRATA_SKIP_BUILD=1 "
	}
	fmt.Printf("+ %sSTRATA_IMAGE_REGISTRY=%s STRATA_IMAGE_TAG=%s STRATA_CLUSTER=%s STRATA_CLUSTER_NAME=%s bash %s\n", skipEnv, registry, tag, cluster, name, script)
	if dryRun {
		return nil
	}
	return cmd.Run()
}

func nsExists(namespace string, t target, dryRun bool) bool {
	if dryRun {
		return true
	}
	cmd := exec.Command("kubectl", append([]string{"get", "namespace", namespace}, t.kubectlFlags()...)...)
	cmd.Stdout = nil
	cmd.Stderr = nil
	return cmd.Run() == nil
}

func waitForDeployments(namespace string, t target, timeout time.Duration, dryRun bool) error {
	if dryRun {
		fmt.Printf("+ kubectl -n %s rollout status deployment/... --timeout=%s\n", namespace, timeout)
		return nil
	}
	deadline := time.Now().Add(timeout)
	for {
		out, err := exec.Command("kubectl", append([]string{
			"-n", namespace, "get", "deploy", "-o", "jsonpath={.items[*].metadata.name}",
		}, t.kubectlFlags()...)...).Output()
		if err == nil {
			names := strings.Fields(string(out))
			if len(names) > 0 {
				for _, name := range names {
					fmt.Printf("waiting for deployment %s/%s ...\n", namespace, name)
					if err := run(false, "kubectl", append([]string{
						"-n", namespace, "rollout", "status", "deployment/" + name,
						"--timeout=" + timeout.String(),
					}, t.kubectlFlags()...)...); err != nil {
						return fmt.Errorf("waiting for %s/%s: %w", namespace, name, err)
					}
				}
				return nil
			}
		}
		if time.Now().After(deadline) {
			return fmt.Errorf("timed out waiting for deployments in namespace %s", namespace)
		}
		time.Sleep(2 * time.Second)
	}
}

func run(dryRun bool, name string, args ...string) error {
	fmt.Printf("+ %s %s\n", name, strings.Join(args, " "))
	if dryRun {
		return nil
	}
	cmd := exec.Command(name, args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}
