-- Private Supabase Storage buckets used by HDC.
-- The application creates missing buckets automatically; this file is
-- useful when provisioning them in advance from the SQL editor.

INSERT INTO storage.buckets (id, name, public) VALUES ('hdc-stage-drawings', 'hdc-stage-drawings', false) ON CONFLICT (id) DO NOTHING;
INSERT INTO storage.buckets (id, name, public) VALUES ('hdc-tool-photos', 'hdc-tool-photos', false) ON CONFLICT (id) DO NOTHING;
INSERT INTO storage.buckets (id, name, public) VALUES ('hdc-backups', 'hdc-backups', false) ON CONFLICT (id) DO NOTHING;
