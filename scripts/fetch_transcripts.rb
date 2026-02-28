#!/usr/bin/env ruby
# frozen_string_literal: true

require "mechanize"
require "nokogiri"
require "yaml"
require "open3"
require "fileutils"
require "json"
require "http/cookie"
require_relative "episode_utils"

CONFIG_PATH = File.expand_path("../config.yml", __dir__)
CONFIG = YAML.load_file(CONFIG_PATH)

TRANSCRIPTS_URL = CONFIG.dig("site", "transcripts_url")
LOGIN_URL = CONFIG.dig("site", "login_url") || "https://fs.blog/wp-login.php"
EPISODES_DIR = File.expand_path("../#{CONFIG.dig("paths", "episodes_dir")}", __dir__)
OP_ITEM = CONFIG.dig("auth", "op_item")
USERNAME_FIELD = CONFIG.dig("auth", "username_field")
PASSWORD_FIELD = CONFIG.dig("auth", "password_field")
COOKIES_PATH = File.expand_path("../tmp/fs_blog_storage.json", __dir__)
LOGIN_SCRIPT = File.expand_path("../scripts/login_and_save_cookies.js", __dir__)

def op_read(item, field)
  stdout, status = Open3.capture2("op", "read", "#{item}/#{field}")
  raise "1Password read failed for #{item}/#{field}" unless status.success?

  stdout.strip
end

def fetch_credentials
  username = ENV["FS_USERNAME"] || op_read(OP_ITEM, USERNAME_FIELD)
  password = ENV["FS_PASSWORD"] || op_read(OP_ITEM, PASSWORD_FIELD)
  [username, password]
end

def login_if_needed(agent, page)
  login_form = page.forms.find { |f| f.fields.any? { |fld| fld.type == "password" } }
  return page unless login_form

  username, password = fetch_credentials

  user_field = login_form.fields.find { |f| f.name == "log" || f.name == "username" || f.name == "email" } ||
               login_form.fields.find { |f| f.type == "text" || f.type == "email" }
  pass_field = login_form.fields.find { |f| f.type == "password" }

  raise "Login form fields not found" unless user_field && pass_field

  user_field.value = username
  pass_field.value = password

  agent.submit(login_form)
end

def login_via_wp(agent)
  login_page = agent.get(LOGIN_URL)
  login_form = login_page.forms.find { |f| f.fields.any? { |fld| fld.type == "password" } }
  return login_page unless login_form

  username, password = fetch_credentials
  user_field = login_form.fields.find { |f| f.name == "log" || f.name == "username" || f.name == "email" } ||
               login_form.fields.find { |f| f.type == "text" || f.type == "email" }
  pass_field = login_form.fields.find { |f| f.type == "password" }

  raise "Login form fields not found" unless user_field && pass_field

  user_field.value = username
  pass_field.value = password

  agent.submit(login_form)
end

def find_login_link(page, base_url)
  href = page.links.map(&:href).compact.find do |link|
    link.include?("login") || link.include?("prime-login") || link.include?("wp-login.php")
  end
  return nil unless href

  normalized_url(href, base_url)
end

def extract_title(page)
  h1 = page.at("h1")
  return h1.text.strip if h1

  page.title&.strip
end

def paywalled?(page)
  text = page.at("body")&.text&.downcase
  return false unless text

  text.include?("prime member") ||
    text.include?("sign in to continue") ||
    text.include?("become a member") ||
    text.include?("log in") && text.include?("password")
end

def normalized_url(href, base_url)
  return href if href.start_with?("http")

  URI.join(base_url, href).to_s
end

def transcript_links_from_page(page, base_url)
  links = page.links.map(&:href).compact.uniq
  links.map { |href| normalized_url(href, base_url) }.select do |href|
    href.start_with?("http") &&
      href.include?("fs.blog") &&
      href.include?("knowledge-project-podcast-transcripts")
  end
end

def pagination_links(page, base_url)
  links = page.links.map(&:href).compact.uniq
  links.map { |href| normalized_url(href, base_url) }.select do |href|
    href.include?("prime-podcast-transcripts") && href.include?("page")
  end
end

def collect_transcript_links(agent, start_url)
  visited = {}
  queue = [start_url]
  transcripts = []

  until queue.empty?
    url = queue.shift
    next if visited[url]

    visited[url] = true
    page = agent.get(url)
    transcripts.concat(transcript_links_from_page(page, start_url))
    pagination_links(page, start_url).each do |link|
      queue << link unless visited[link]
    end
  end

  transcripts.uniq
end

def dump_debug(page, label)
  debug_dir = File.expand_path("../tmp", __dir__)
  FileUtils.mkdir_p(debug_dir)
  File.write(File.join(debug_dir, "#{label}.html"), page.body)
end

def load_playwright_cookies(agent, path)
  return false unless File.exist?(path)

  data = JSON.parse(File.read(path))
  cookies = data["cookies"] || []
  cookies.each do |cookie|
    expires = cookie["expires"]
    expires = nil if expires.nil? || expires <= 0
    jar_cookie = HTTP::Cookie.new(
      cookie["name"],
      cookie["value"],
      domain: cookie["domain"],
      path: cookie["path"] || "/",
      secure: cookie["secure"],
      httponly: cookie["httpOnly"],
      expires: expires ? Time.at(expires) : nil
    )
    agent.cookie_jar.add(jar_cookie)
  end

  !cookies.empty?
end

def refresh_cookies_via_playwright
  return false unless ENV["PLAYWRIGHT_LOGIN"] == "1"

  system("node", LOGIN_SCRIPT)
end

def ensure_logged_in(agent)
  load_playwright_cookies(agent, COOKIES_PATH)
  page = agent.get(TRANSCRIPTS_URL)
  return page unless paywalled?(page)

  unless refresh_cookies_via_playwright
    dump_debug(page, "login_failed")
    raise "Paywall detected. Run `HEADLESS=0 node scripts/login_and_save_cookies.js` to refresh cookies, then re-run."
  end

  load_playwright_cookies(agent, COOKIES_PATH)
  page = agent.get(TRANSCRIPTS_URL)
  return page unless paywalled?(page)

  login_link = find_login_link(page, TRANSCRIPTS_URL)
  page = agent.get(login_link) if login_link
  page = login_if_needed(agent, page)
  page = login_via_wp(agent) if paywalled?(page)

  page = agent.get(TRANSCRIPTS_URL)
  if paywalled?(page)
    dump_debug(page, "login_failed")
    raise "Login failed; still seeing paywall on #{TRANSCRIPTS_URL}"
  end

  page
end

def extract_content_html(page)
  content = page.at(".entry-content") || page.at("article") || page.at("main") || page.at("body")
  return nil unless content

  content.search("script, style, nav, aside, footer, header").remove
  content.inner_html
end

EpisodeUtils.ensure_dir(EPISODES_DIR)

agent = Mechanize.new
agent.user_agent_alias = "Mac Safari"
agent.follow_meta_refresh = true

page = ensure_logged_in(agent)

links = collect_transcript_links(agent, TRANSCRIPTS_URL)
if links.empty?
  warn "No transcript links found on the transcripts page."
end

links.each do |link|
  puts "Fetching #{link}..."
  episode_page = agent.get(link)
  if paywalled?(episode_page)
    warn "  Paywall detected; login may have failed for #{link}"
    next
  end

  title = extract_title(episode_page) || "Untitled Episode"
  number = EpisodeUtils.extract_episode_number(title) ||
           EpisodeUtils.extract_episode_number_from_url(link)
  guest_slug = EpisodeUtils.extract_guest_name(title)
  guest_slug = EpisodeUtils.slug_from_url(link) if guest_slug == "unknown-guest"
  folder_name = EpisodeUtils.episode_folder_name(number, guest_slug)
  episode_dir = File.join(EPISODES_DIR, folder_name)
  transcript_path = File.join(episode_dir, "transcript.md")
  metadata_path = File.join(episode_dir, "episode.yml")

  if File.exist?(transcript_path)
    puts "  Skipping (already downloaded): #{folder_name}"
    next
  end

  html = extract_content_html(episode_page)
  unless html
    warn "  Could not extract transcript content for #{link}"
    next
  end

  markdown = EpisodeUtils.html_to_markdown(html)
  EpisodeUtils.ensure_dir(episode_dir)

  File.write(transcript_path, markdown)
  File.write(metadata_path, {
    "title" => title,
    "url" => link,
    "episode_number" => number,
    "guest_slug" => guest_slug
  }.to_yaml)

  puts "  Saved to #{episode_dir}"
end
