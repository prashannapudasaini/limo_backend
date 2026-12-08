--
-- PostgreSQL database dump
--

\restrict UryJjOKuF7kBQ2IbpTvm16F7UhFNmW0QHhqwQ8ovMnnmQs6PzP2bY3FuzvKWjJb

-- Dumped from database version 18.4
-- Dumped by pg_dump version 18.4

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: pg_trgm; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;


--
-- Name: EXTENSION pg_trgm; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_trgm IS 'text similarity measurement and index searching based on trigrams';


--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


--
-- Name: uuid-ossp; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS "uuid-ossp" WITH SCHEMA public;


--
-- Name: EXTENSION "uuid-ossp"; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION "uuid-ossp" IS 'generate universally unique identifiers (UUIDs)';


--
-- Name: booking_status_enum; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.booking_status_enum AS ENUM (
    'New Request',
    'Under Review',
    'Quote Sent',
    'Awaiting Customer Response',
    'Confirmed',
    'Chauffeur Dispatched',
    'Completed',
    'Cancelled'
);


--
-- Name: flight_type_enum; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.flight_type_enum AS ENUM (
    'arrival',
    'departure'
);


--
-- Name: pricing_item_type_enum; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.pricing_item_type_enum AS ENUM (
    'vehicle',
    'airport',
    'corridor',
    'hourly',
    'service'
);


--
-- Name: trip_type_enum; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.trip_type_enum AS ENUM (
    'one_way',
    'round_trip',
    'hourly'
);


--
-- Name: user_role_enum; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.user_role_enum AS ENUM (
    'superadmin',
    'dispatcher',
    'manager',
    'chauffeur'
);


--
-- Name: user_status_enum; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.user_status_enum AS ENUM (
    'active',
    'suspended',
    'deactivated'
);


--
-- Name: vehicle_category_enum; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.vehicle_category_enum AS ENUM (
    'Executive Sedan',
    'Luxury SUV',
    'Stretch Limousine',
    'Jet Sprinter / Van',
    'Executive Coach',
    'Sedan',
    'SUV',
    'Executive Van',
    'Limousine'
);


--
-- Name: generate_eel_reference_code(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.generate_eel_reference_code() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
  new_code VARCHAR(50);
  year_str VARCHAR(4);
BEGIN
  IF NEW.reference_code IS NULL OR NEW.reference_code = '' THEN
    year_str := to_char(CURRENT_DATE, 'YYYY');
    LOOP
      new_code := 'EEL-' || year_str || '-' || floor(random() * 90000 + 10000)::INT;
      EXIT WHEN NOT EXISTS (SELECT 1 FROM bookings WHERE reference_code = new_code);
    END LOOP;
    NEW.reference_code := new_code;
  END IF;
  RETURN NEW;
END;
$$;


--
-- Name: log_booking_status_change(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.log_booking_status_change() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF (OLD.status IS DISTINCT FROM NEW.status) THEN
    INSERT INTO activity_logs (user_email, user_name, action, details, created_at)
    VALUES (
      'system@everestlimo.com',
      'Dispatch Automation',
      'Booking Status Changed',
      'Reference ' || NEW.reference_code || ' status updated from "' || OLD.status || '" to "' || NEW.status || '"',
      CURRENT_TIMESTAMP
    );
  END IF;
  RETURN NEW;
END;
$$;


--
-- Name: update_modified_column(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.update_modified_column() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  NEW.updated_at = CURRENT_TIMESTAMP;
  RETURN NEW;
END;
$$;


--
-- Name: update_pages_cms_last_updated(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.update_pages_cms_last_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  NEW.last_updated = CURRENT_TIMESTAMP;
  RETURN NEW;
END;
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: activity_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.activity_logs (
    id bigint NOT NULL,
    user_id bigint,
    user_email character varying(255) NOT NULL,
    user_name character varying(150) NOT NULL,
    action character varying(100) NOT NULL,
    details text,
    ip_address character varying(45) DEFAULT '127.0.0.1'::character varying,
    user_agent text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: activity_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.activity_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: activity_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.activity_logs_id_seq OWNED BY public.activity_logs.id;


--
-- Name: airports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.airports (
    id bigint NOT NULL,
    code character varying(10) NOT NULL,
    name character varying(200) NOT NULL,
    city character varying(150) NOT NULL,
    hub_type character varying(100) DEFAULT 'Commercial & Private FBO'::character varying,
    base_rate numeric(10,2) DEFAULT 195.00,
    est_time character varying(50),
    est_distance character varying(50),
    service_details text,
    pickup_info text,
    dropoff_info text,
    image character varying(500),
    is_active boolean DEFAULT true NOT NULL,
    display_order integer DEFAULT 1 NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: airports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.airports_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: airports_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.airports_id_seq OWNED BY public.airports.id;


--
-- Name: bookings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bookings (
    id bigint NOT NULL,
    uuid uuid DEFAULT gen_random_uuid() NOT NULL,
    reference_code character varying(50) NOT NULL,
    status public.booking_status_enum DEFAULT 'New Request'::public.booking_status_enum NOT NULL,
    service_type character varying(150) DEFAULT 'Airport Transportation'::character varying NOT NULL,
    trip_type public.trip_type_enum DEFAULT 'one_way'::public.trip_type_enum NOT NULL,
    pickup_location text NOT NULL,
    dropoff_location text NOT NULL,
    pickup_date date NOT NULL,
    pickup_time time without time zone NOT NULL,
    return_date date,
    return_time time without time zone,
    passengers smallint DEFAULT 1 NOT NULL,
    luggage smallint DEFAULT 1 NOT NULL,
    vehicle_preference character varying(150) DEFAULT 'Executive Luxury Sedan'::character varying NOT NULL,
    vehicle_id bigint,
    airport_code character varying(10),
    flight_type public.flight_type_enum,
    airline character varying(100),
    flight_number character varying(50),
    flight_date date,
    flight_time time without time zone,
    meet_greet_type character varying(50) DEFAULT 'baggage_claim'::character varying,
    tablet_name character varying(150),
    full_name character varying(150) NOT NULL,
    email character varying(255) NOT NULL,
    phone character varying(50) NOT NULL,
    special_requests text,
    customer_notes text,
    booker_name character varying(150),
    booker_email character varying(255),
    passenger_name character varying(150),
    passenger_phone character varying(50),
    billing_reference character varying(100),
    internal_notes text,
    assigned_chauffeur_id bigint,
    estimated_quote numeric(10,2),
    final_price numeric(10,2),
    currency character varying(10) DEFAULT 'USD'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    duration_hours smallint DEFAULT 3,
    quote_breakdown jsonb DEFAULT '{"total": 0.00, "base_fare": 0.00, "airport_fee": 0.00, "meet_greet_fee": 0.00, "tolls_estimated": 0.00, "chauffeur_gratuity": 0.00}'::jsonb,
    payment_method character varying(50) DEFAULT 'card'::character varying,
    payment_status character varying(50) DEFAULT 'pending'::character varying,
    transportation_fare numeric(10,2),
    gratuity_percentage numeric(5,2) DEFAULT 0,
    gratuity_amount numeric(10,2) DEFAULT 0,
    gratuity_method character varying(30) DEFAULT 'none'::character varying,
    gratuity_submitted_at timestamp with time zone,
    total_charged numeric(10,2),
    billable_hours numeric(5,2) DEFAULT 3.00,
    garage_travel_charge numeric(10,2) DEFAULT 0.00,
    tolls_amount numeric(10,2) DEFAULT 0.00,
    parking_amount numeric(10,2) DEFAULT 0.00,
    additional_fees numeric(10,2) DEFAULT 0.00,
    payment_reference character varying(120),
    CONSTRAINT bookings_luggage_check CHECK ((luggage >= 0)),
    CONSTRAINT bookings_passengers_check CHECK ((passengers > 0))
);


--
-- Name: bookings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.bookings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: bookings_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.bookings_id_seq OWNED BY public.bookings.id;


--
-- Name: chat_conversations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.chat_conversations (
    id bigint NOT NULL,
    session_id character varying(100) NOT NULL,
    client_ip character varying(45),
    visitor_email character varying(255),
    visitor_phone character varying(50),
    summary text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: chat_conversations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.chat_conversations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: chat_conversations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.chat_conversations_id_seq OWNED BY public.chat_conversations.id;


--
-- Name: chat_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.chat_messages (
    id bigint NOT NULL,
    conversation_id bigint,
    sender character varying(20) NOT NULL,
    content text NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT chat_messages_sender_check CHECK (((sender)::text = ANY ((ARRAY['user'::character varying, 'assistant'::character varying])::text[])))
);


--
-- Name: chat_messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.chat_messages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: chat_messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.chat_messages_id_seq OWNED BY public.chat_messages.id;


--
-- Name: contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.contacts (
    id bigint NOT NULL,
    uuid uuid DEFAULT gen_random_uuid() NOT NULL,
    name character varying(150) NOT NULL,
    email character varying(255) NOT NULL,
    phone character varying(50),
    subject character varying(255) DEFAULT 'General Dispatch Enquiry'::character varying,
    message text NOT NULL,
    is_read boolean DEFAULT false NOT NULL,
    internal_notes text,
    responded_by bigint,
    responded_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: contacts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.contacts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: contacts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.contacts_id_seq OWNED BY public.contacts.id;


--
-- Name: driver_gratuities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.driver_gratuities (
    id integer NOT NULL,
    booking_id bigint NOT NULL,
    driver_id bigint,
    gratuity_amount numeric(10,2) DEFAULT 0.00 NOT NULL,
    gratuity_type character varying(30) DEFAULT 'none'::character varying NOT NULL,
    gratuity_percentage numeric(5,2) DEFAULT 0.00,
    payment_method character varying(30) DEFAULT 'none'::character varying NOT NULL,
    payment_status character varying(30) DEFAULT 'recorded'::character varying NOT NULL,
    payment_reference character varying(120),
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: driver_gratuities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.driver_gratuities_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: driver_gratuities_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.driver_gratuities_id_seq OWNED BY public.driver_gratuities.id;


--
-- Name: fleet; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.fleet (
    id bigint NOT NULL,
    uuid uuid DEFAULT gen_random_uuid() NOT NULL,
    name character varying(150) NOT NULL,
    subtitle character varying(255),
    category public.vehicle_category_enum NOT NULL,
    passengers smallint DEFAULT 3 NOT NULL,
    luggage smallint DEFAULT 3 NOT NULL,
    base_rate numeric(10,2) DEFAULT 195.00 NOT NULL,
    hourly_rate numeric(10,2) DEFAULT 115.00 NOT NULL,
    price_display character varying(100) DEFAULT 'From $195 Flat • $115/hr'::character varying,
    image character varying(500) NOT NULL,
    gallery text[] DEFAULT '{}'::text[],
    description text,
    features text[] DEFAULT '{}'::text[],
    legroom character varying(100),
    noise_level character varying(100),
    amenities text[] DEFAULT '{}'::text[],
    seo_keywords text,
    featured boolean DEFAULT false NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    display_order integer DEFAULT 1 NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    tagline character varying(255),
    CONSTRAINT fleet_luggage_check CHECK ((luggage >= 0)),
    CONSTRAINT fleet_passengers_check CHECK ((passengers > 0))
);


--
-- Name: fleet_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.fleet_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: fleet_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.fleet_id_seq OWNED BY public.fleet.id;


--
-- Name: media; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.media (
    id character varying(100) NOT NULL,
    name character varying(255) NOT NULL,
    url character varying(500) NOT NULL,
    category character varying(100) DEFAULT 'General Media'::character varying NOT NULL,
    title character varying(255) DEFAULT 'Executive Media Photograph'::character varying,
    alt character varying(255) DEFAULT 'Everest Executive Limo Photograph'::character varying,
    size character varying(50),
    format character varying(20) DEFAULT 'WEBP'::character varying,
    width integer,
    height integer,
    uploaded_by bigint,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: pages_cms; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pages_cms (
    id character varying(100) NOT NULL,
    slug character varying(100) NOT NULL,
    name character varying(150) NOT NULL,
    title character varying(255) NOT NULL,
    meta_description text,
    sections jsonb DEFAULT '{}'::jsonb NOT NULL,
    last_updated timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    status character varying(50) DEFAULT 'published'::character varying
);


--
-- Name: pricing_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pricing_rules (
    id bigint NOT NULL,
    item_type public.pricing_item_type_enum DEFAULT 'vehicle'::public.pricing_item_type_enum NOT NULL,
    item_id bigint,
    title character varying(200) NOT NULL,
    origin_city character varying(150),
    destination_hub character varying(150),
    base_rate numeric(10,2),
    hourly_rate numeric(10,2),
    minimum_hours smallint DEFAULT 3,
    display_text character varying(150) DEFAULT 'Contact for quote'::character varying,
    custom_quote_note text,
    is_visible boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: pricing_rules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.pricing_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pricing_rules_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pricing_rules_id_seq OWNED BY public.pricing_rules.id;


--
-- Name: sent_emails_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sent_emails_log (
    id bigint NOT NULL,
    booking_id bigint,
    recipient_email character varying(255) NOT NULL,
    email_type character varying(100) NOT NULL,
    subject character varying(255) NOT NULL,
    status character varying(50) DEFAULT 'sent'::character varying NOT NULL,
    error_message text,
    sent_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: sent_emails_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sent_emails_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sent_emails_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sent_emails_log_id_seq OWNED BY public.sent_emails_log.id;


--
-- Name: service_areas; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.service_areas (
    id bigint NOT NULL,
    key character varying(50) NOT NULL,
    state character varying(100) NOT NULL,
    status character varying(100) DEFAULT 'Active Service Corridor'::character varying,
    description text,
    cities text[] DEFAULT '{}'::text[],
    airports text[] DEFAULT '{}'::text[],
    is_active boolean DEFAULT true NOT NULL,
    display_order integer DEFAULT 1 NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: service_areas_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.service_areas_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: service_areas_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.service_areas_id_seq OWNED BY public.service_areas.id;


--
-- Name: services; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.services (
    id bigint NOT NULL,
    uuid uuid DEFAULT gen_random_uuid() NOT NULL,
    slug character varying(100) NOT NULL,
    title character varying(150) NOT NULL,
    service_param character varying(150),
    category character varying(100) DEFAULT 'Executive'::character varying,
    price_display character varying(100) DEFAULT 'Contact for quote'::character varying,
    hourly_rate numeric(10,2),
    description text,
    benefits text[] DEFAULT '{}'::text[],
    image character varying(500) NOT NULL,
    featured boolean DEFAULT false NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    display_order integer DEFAULT 1 NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: services_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.services_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: services_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.services_id_seq OWNED BY public.services.id;


--
-- Name: settings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.settings (
    id smallint DEFAULT 1 NOT NULL,
    company_name character varying(200) DEFAULT 'Everest Executive Limousine'::character varying NOT NULL,
    phone character varying(50) DEFAULT '+1 (717) 555-0199'::character varying NOT NULL,
    email character varying(255) DEFAULT 'reservations@everestlimo.com'::character varying NOT NULL,
    dispatch_email character varying(255) DEFAULT 'booking@everestlimo.com'::character varying NOT NULL,
    address text DEFAULT 'Harrisburg, PA — Serving PA, NY, NJ & Washington D.C.'::text NOT NULL,
    business_hours character varying(100) DEFAULT '24/7 Operations & Dispatch'::character varying NOT NULL,
    logo_url character varying(500) DEFAULT '/images/home/limologo.png'::character varying,
    social_links jsonb DEFAULT '{"facebook": "", "linkedin": "", "instagram": ""}'::jsonb,
    seo jsonb DEFAULT '{"keywords": "", "meta_title": "", "meta_description": ""}'::jsonb,
    notifications jsonb DEFAULT '{"smtp_enabled": false, "email_on_new_booking": true, "email_on_new_contact": true}'::jsonb,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT settings_id_check CHECK ((id = 1))
);


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id bigint NOT NULL,
    uuid uuid DEFAULT gen_random_uuid() NOT NULL,
    email character varying(255) NOT NULL,
    password_hash character varying(255) NOT NULL,
    full_name character varying(150) NOT NULL,
    role public.user_role_enum DEFAULT 'dispatcher'::public.user_role_enum NOT NULL,
    status public.user_status_enum DEFAULT 'active'::public.user_status_enum NOT NULL,
    phone character varying(50),
    last_login timestamp with time zone,
    password_reset_token character varying(255),
    password_reset_expires timestamp with time zone,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;


--
-- Name: activity_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_logs ALTER COLUMN id SET DEFAULT nextval('public.activity_logs_id_seq'::regclass);


--
-- Name: airports id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.airports ALTER COLUMN id SET DEFAULT nextval('public.airports_id_seq'::regclass);


--
-- Name: bookings id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bookings ALTER COLUMN id SET DEFAULT nextval('public.bookings_id_seq'::regclass);


--
-- Name: chat_conversations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_conversations ALTER COLUMN id SET DEFAULT nextval('public.chat_conversations_id_seq'::regclass);


--
-- Name: chat_messages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages ALTER COLUMN id SET DEFAULT nextval('public.chat_messages_id_seq'::regclass);


--
-- Name: contacts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts ALTER COLUMN id SET DEFAULT nextval('public.contacts_id_seq'::regclass);


--
-- Name: driver_gratuities id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.driver_gratuities ALTER COLUMN id SET DEFAULT nextval('public.driver_gratuities_id_seq'::regclass);


--
-- Name: fleet id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fleet ALTER COLUMN id SET DEFAULT nextval('public.fleet_id_seq'::regclass);


--
-- Name: pricing_rules id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pricing_rules ALTER COLUMN id SET DEFAULT nextval('public.pricing_rules_id_seq'::regclass);


--
-- Name: sent_emails_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sent_emails_log ALTER COLUMN id SET DEFAULT nextval('public.sent_emails_log_id_seq'::regclass);


--
-- Name: service_areas id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_areas ALTER COLUMN id SET DEFAULT nextval('public.service_areas_id_seq'::regclass);


--
-- Name: services id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.services ALTER COLUMN id SET DEFAULT nextval('public.services_id_seq'::regclass);


--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Name: activity_logs activity_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_logs
    ADD CONSTRAINT activity_logs_pkey PRIMARY KEY (id);


--
-- Name: airports airports_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.airports
    ADD CONSTRAINT airports_code_key UNIQUE (code);


--
-- Name: airports airports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.airports
    ADD CONSTRAINT airports_pkey PRIMARY KEY (id);


--
-- Name: bookings bookings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_pkey PRIMARY KEY (id);


--
-- Name: bookings bookings_reference_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_reference_code_key UNIQUE (reference_code);


--
-- Name: bookings bookings_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_uuid_key UNIQUE (uuid);


--
-- Name: chat_conversations chat_conversations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_conversations
    ADD CONSTRAINT chat_conversations_pkey PRIMARY KEY (id);


--
-- Name: chat_conversations chat_conversations_session_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_conversations
    ADD CONSTRAINT chat_conversations_session_id_key UNIQUE (session_id);


--
-- Name: chat_messages chat_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages
    ADD CONSTRAINT chat_messages_pkey PRIMARY KEY (id);


--
-- Name: contacts contacts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT contacts_pkey PRIMARY KEY (id);


--
-- Name: contacts contacts_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT contacts_uuid_key UNIQUE (uuid);


--
-- Name: driver_gratuities driver_gratuities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.driver_gratuities
    ADD CONSTRAINT driver_gratuities_pkey PRIMARY KEY (id);


--
-- Name: fleet fleet_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fleet
    ADD CONSTRAINT fleet_pkey PRIMARY KEY (id);


--
-- Name: fleet fleet_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fleet
    ADD CONSTRAINT fleet_uuid_key UNIQUE (uuid);


--
-- Name: media media_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media
    ADD CONSTRAINT media_pkey PRIMARY KEY (id);


--
-- Name: pages_cms pages_cms_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pages_cms
    ADD CONSTRAINT pages_cms_pkey PRIMARY KEY (id);


--
-- Name: pages_cms pages_cms_slug_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pages_cms
    ADD CONSTRAINT pages_cms_slug_key UNIQUE (slug);


--
-- Name: pricing_rules pricing_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pricing_rules
    ADD CONSTRAINT pricing_rules_pkey PRIMARY KEY (id);


--
-- Name: sent_emails_log sent_emails_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sent_emails_log
    ADD CONSTRAINT sent_emails_log_pkey PRIMARY KEY (id);


--
-- Name: service_areas service_areas_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_areas
    ADD CONSTRAINT service_areas_key_key UNIQUE (key);


--
-- Name: service_areas service_areas_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_areas
    ADD CONSTRAINT service_areas_pkey PRIMARY KEY (id);


--
-- Name: services services_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.services
    ADD CONSTRAINT services_pkey PRIMARY KEY (id);


--
-- Name: services services_slug_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.services
    ADD CONSTRAINT services_slug_key UNIQUE (slug);


--
-- Name: services services_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.services
    ADD CONSTRAINT services_uuid_key UNIQUE (uuid);


--
-- Name: settings settings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.settings
    ADD CONSTRAINT settings_pkey PRIMARY KEY (id);


--
-- Name: users users_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_email_key UNIQUE (email);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: users users_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_uuid_key UNIQUE (uuid);


--
-- Name: idx_activity_logs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_activity_logs_created_at ON public.activity_logs USING btree (created_at DESC);


--
-- Name: idx_activity_logs_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_activity_logs_user_id ON public.activity_logs USING btree (user_id);


--
-- Name: idx_airports_active_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_airports_active_order ON public.airports USING btree (is_active, display_order);


--
-- Name: idx_bookings_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bookings_created_at ON public.bookings USING btree (created_at DESC);


--
-- Name: idx_bookings_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bookings_email ON public.bookings USING btree (email);


--
-- Name: idx_bookings_pickup_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bookings_pickup_date ON public.bookings USING btree (pickup_date);


--
-- Name: idx_bookings_search_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bookings_search_trgm ON public.bookings USING gin (((((((((((((full_name)::text || ' '::text) || (email)::text) || ' '::text) || (phone)::text) || ' '::text) || pickup_location) || ' '::text) || dropoff_location) || ' '::text) || (reference_code)::text)) public.gin_trgm_ops);


--
-- Name: idx_bookings_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bookings_status ON public.bookings USING btree (status);


--
-- Name: idx_chat_messages_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_chat_messages_conversation_id ON public.chat_messages USING btree (conversation_id, created_at);


--
-- Name: idx_contacts_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_contacts_created_at ON public.contacts USING btree (created_at DESC);


--
-- Name: idx_contacts_is_read; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_contacts_is_read ON public.contacts USING btree (is_read);


--
-- Name: idx_driver_gratuities_booking_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_driver_gratuities_booking_id ON public.driver_gratuities USING btree (booking_id);


--
-- Name: idx_fleet_active_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_fleet_active_order ON public.fleet USING btree (is_active, display_order);


--
-- Name: idx_fleet_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_fleet_category ON public.fleet USING btree (category);


--
-- Name: idx_media_category_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_media_category_created ON public.media USING btree (category, created_at DESC);


--
-- Name: idx_pages_cms_sections; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_pages_cms_sections ON public.pages_cms USING gin (sections);


--
-- Name: idx_pricing_rules_type_visible; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_pricing_rules_type_visible ON public.pricing_rules USING btree (item_type, is_visible);


--
-- Name: idx_sent_emails_log_booking_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sent_emails_log_booking_id ON public.sent_emails_log USING btree (booking_id);


--
-- Name: idx_sent_emails_log_sent_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sent_emails_log_sent_at ON public.sent_emails_log USING btree (sent_at DESC);


--
-- Name: idx_service_areas_active_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_service_areas_active_order ON public.service_areas USING btree (is_active, display_order);


--
-- Name: idx_services_active_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_services_active_order ON public.services USING btree (is_active, display_order);


--
-- Name: airports trg_airports_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_airports_updated_at BEFORE UPDATE ON public.airports FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: bookings trg_bookings_reference_code; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_bookings_reference_code BEFORE INSERT ON public.bookings FOR EACH ROW EXECUTE FUNCTION public.generate_eel_reference_code();


--
-- Name: bookings trg_bookings_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_bookings_updated_at BEFORE UPDATE ON public.bookings FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: chat_conversations trg_chat_conversations_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_chat_conversations_updated_at BEFORE UPDATE ON public.chat_conversations FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: contacts trg_contacts_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_contacts_updated_at BEFORE UPDATE ON public.contacts FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: fleet trg_fleet_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_fleet_updated_at BEFORE UPDATE ON public.fleet FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: bookings trg_log_booking_status; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_log_booking_status AFTER UPDATE OF status ON public.bookings FOR EACH ROW EXECUTE FUNCTION public.log_booking_status_change();


--
-- Name: pages_cms trg_pages_cms_last_updated; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_pages_cms_last_updated BEFORE UPDATE ON public.pages_cms FOR EACH ROW EXECUTE FUNCTION public.update_pages_cms_last_updated();


--
-- Name: pricing_rules trg_pricing_rules_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_pricing_rules_updated_at BEFORE UPDATE ON public.pricing_rules FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: service_areas trg_service_areas_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_service_areas_updated_at BEFORE UPDATE ON public.service_areas FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: services trg_services_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_services_updated_at BEFORE UPDATE ON public.services FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: settings trg_settings_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_settings_updated_at BEFORE UPDATE ON public.settings FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: users trg_users_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_users_updated_at BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION public.update_modified_column();


--
-- Name: activity_logs activity_logs_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_logs
    ADD CONSTRAINT activity_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: bookings bookings_airport_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_airport_code_fkey FOREIGN KEY (airport_code) REFERENCES public.airports(code) ON UPDATE CASCADE ON DELETE SET NULL;


--
-- Name: bookings bookings_assigned_chauffeur_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_assigned_chauffeur_id_fkey FOREIGN KEY (assigned_chauffeur_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: bookings bookings_vehicle_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bookings
    ADD CONSTRAINT bookings_vehicle_id_fkey FOREIGN KEY (vehicle_id) REFERENCES public.fleet(id) ON DELETE SET NULL;


--
-- Name: chat_messages chat_messages_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages
    ADD CONSTRAINT chat_messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.chat_conversations(id) ON DELETE CASCADE;


--
-- Name: contacts contacts_responded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT contacts_responded_by_fkey FOREIGN KEY (responded_by) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: driver_gratuities driver_gratuities_booking_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.driver_gratuities
    ADD CONSTRAINT driver_gratuities_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES public.bookings(id) ON DELETE CASCADE;


--
-- Name: driver_gratuities driver_gratuities_driver_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.driver_gratuities
    ADD CONSTRAINT driver_gratuities_driver_id_fkey FOREIGN KEY (driver_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: media media_uploaded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media
    ADD CONSTRAINT media_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: sent_emails_log sent_emails_log_booking_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sent_emails_log
    ADD CONSTRAINT sent_emails_log_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES public.bookings(id) ON DELETE SET NULL;


--
-- PostgreSQL database dump complete
--

\unrestrict UryJjOKuF7kBQ2IbpTvm16F7UhFNmW0QHhqwQ8ovMnnmQs6PzP2bY3FuzvKWjJb

