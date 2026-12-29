import { assetUrl } from "../api/client";
import taskLogo from "../assets/task-logo.svg";

/** Logos dos servicos que o proprio sistema instala, pelo nome do subdominio */
const CATALOG_LOGOS: Record<string, string> = { taskhoster: taskLogo };

interface ServiceIconProps {
  service: { slug: string; icon?: string | null; image_url?: string | null };
  size: number;
}

/** A imagem do servico: a enviada no cadastro, o logo do servico instalado pelo sistema ou, sem nenhum, o icone. */
export default function ServiceIcon({ service, size }: ServiceIconProps) {
  const src = service.image_url ? assetUrl(service.image_url) : CATALOG_LOGOS[service.slug];
  if (src) return <img src={src} alt="" width={size} height={size} style={{ objectFit: "contain", flexShrink: 0 }} />;
  return (
    <span className="material-symbols-outlined" style={{ fontSize: size }} aria-hidden="true">
      {service.icon || "apps"}
    </span>
  );
}
