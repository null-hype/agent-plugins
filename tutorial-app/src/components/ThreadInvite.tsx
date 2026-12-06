import { useEffect, useState } from 'react';
import ThreadSpeaker from './ThreadSpeaker';

/** A link can carry a ref. The card thanks the reader and passes the ref through in the email subject. */
const EMAIL = 'richard@tidelands.dev';

export default function ThreadInvite() {
  const [role, setRole] = useState('');
  useEffect(() => { setRole(new URLSearchParams(window.location.search).get('r') ?? ''); }, []);
  const ref = role.trim().slice(0, 40).replace(/[^\w-]/g, '');

  const request = 'Send me the replay';
  const subject = ref ? `${request} (ref: ${ref})` : request;
  const body = "Hi Richard,\n\nPlease send me your handoff replay and source-linked findings.\n";
  const mail = `mailto:${EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;

  return (
    <div className="ti">
      <ThreadSpeaker name="Richard" human />
      {ref && <p className="ti-hello">Thanks for reading.</p>}
      <h2 className="ti-title">Want the replay and source notes?</h2>
      <p>Email me and I’ll send them.</p>
      <p className="ti-actions"><a className="ti-cta" href={mail}>{request}</a> <a href={`mailto:${EMAIL}`}>{EMAIL}</a></p>
      <p className="ti-or"><a href="https://www.linkedin.com/in/richardanthonydev/">LinkedIn ↗</a></p>
    </div>
  );
}
