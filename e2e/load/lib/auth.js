import { config, requireToken } from "./config.js";

export function authHeaders(service, options = {}) {
  const headers = {};
  if (service === "doctor") {
    headers.Authorization = `Bearer ${requireToken("doctor")}`;
    headers["X-Doctor-Tenant"] = config.tenant;
  } else if (service === "monofs") {
    headers.Authorization = `Bearer ${requireToken("monofs")}`;
  } else if (service === "agent") {
    headers.Authorization = `Bearer ${requireToken("agent")}`;
  } else if (service === "atlas" || service === "atlasGateway") {
    headers.Authorization = `Bearer ${requireToken("atlas")}`;
  } else if (service === "lbEdge") {
    headers.Authorization = `Bearer ${requireToken("lbEdge")}`;
  } else if (service === "guardian") {
    if (config.cookies.guardian) {
      headers.Cookie = config.cookies.guardian;
    } else if (options.m2m) {
      const token = requireToken("guardian");
      headers.Authorization = `Bearer ${token}`;
      headers["X-Guardian-Internal-Token"] = token;
    } else {
      const token = config.tokens.guardianInternal;
      if (token) headers["X-Guardian-Internal-Token"] = token;
    }
  } else if (service === "kestrel") {
    if (config.cookies.kestrel) {
      headers.Cookie = config.cookies.kestrel;
    } else if (config.tokens.kestrel) {
      headers.Authorization = `Bearer ${config.tokens.kestrel}`;
    }
  } else if (service === "forge") {
    headers["X-Forge-Token"] = requireToken("forge");
  } else if (service === "atlasGatewayKey" && config.tokens.atlasVirtualKey) {
    headers.Authorization = `Bearer ${config.tokens.atlasVirtualKey}`;
  }
  return headers;
}

export function hasAuth(service) {
  if (service === "guardian") return Boolean(config.cookies.guardian || config.tokens.guardian || config.tokens.guardianInternal);
  if (service === "kestrel") return Boolean(config.cookies.kestrel || config.tokens.kestrel);
  if (service === "doctor") return Boolean(config.tokens.doctor);
  if (service === "monofs") return Boolean(config.tokens.monofs);
  if (service === "agent") return Boolean(config.tokens.agent);
  if (service === "atlas" || service === "atlasGateway") return Boolean(config.tokens.atlas);
  if (service === "lbEdge") return Boolean(config.tokens.lbEdge);
  return true;
}
