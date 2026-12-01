\set ON_ERROR_STOP on

SELECT format('CREATE ROLE metabase_reader LOGIN PASSWORD %L', :'metabase_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'metabase_reader')
\gexec

ALTER ROLE metabase_reader LOGIN PASSWORD :'metabase_password';
GRANT CONNECT ON DATABASE qa_kit TO metabase_reader;
GRANT USAGE ON SCHEMA public TO metabase_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO metabase_reader;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO metabase_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE qa IN SCHEMA public
    GRANT SELECT ON TABLES TO metabase_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE qa IN SCHEMA public
    GRANT SELECT ON SEQUENCES TO metabase_reader;
